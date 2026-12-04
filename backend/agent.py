"""
The research agent, as a LangGraph graph.

    START -> planner -> researcher --(more sub-questions?)--> researcher (loop)
                              |
                              +--(done)--> writer -> critic --(needs work?)--> writer (loop, max once)
                                                       |
                                                       +--(good enough)--> END

Four nodes, each with ONE job:
  planner     breaks the question into sub-questions
  researcher  answers ONE sub-question using the tools (called once per sub-question)
  writer      turns all findings into a cited report
  critic      checks the report against the findings, may send it back

Everything the nodes share lives in ResearchState.
"""

import json
import operator
import re
from datetime import date
from typing import Annotated, TypedDict

from langchain_core.messages import HumanMessage, SystemMessage, ToolMessage
from langgraph.graph import END, START, StateGraph

from prompts import CRITIC_PROMPT, PLANNER_PROMPT, RESEARCHER_FINAL_PROMPT, RESEARCHER_PROMPT, WRITER_PROMPT

# Limits: these are what keep a run from looping or spending forever.
MAX_SUB_QUESTIONS = 5
MAX_TOOL_ROUNDS = 3      # tool-calling rounds per sub-question
MAX_NOTES_CHARS = 12000  # cap on gathered material handed to the forced final answer
MAX_REVISIONS = 1        # how many times the critic can send the draft back


# ---------------------------------------------------------------------------
# State: the shared notebook every node reads from and writes to
# ---------------------------------------------------------------------------

class ResearchState(TypedDict, total=False):
    question: str
    sub_questions: list[str]
    current: int                                   # index of the sub-question being researched
    findings: Annotated[list[dict], operator.add]  # each node *adds* to this list
    draft: str                                     # report body written by the writer
    report: str                                    # draft + Sources section (final output)
    drafts: int                                    # how many drafts have been written
    verdict: str                                   # "pass" or "revise"
    critique: str                                  # critic's feedback for the writer


def new_state(question: str) -> ResearchState:
    return {
        "question": question.strip(),
        "sub_questions": [],
        "current": 0,
        "findings": [],
        "draft": "",
        "report": "",
        "drafts": 0,
        "verdict": "",
        "critique": "",
    }


# ---------------------------------------------------------------------------
# Small helpers (pure functions, easy to test)
# ---------------------------------------------------------------------------

def text_of(message) -> str:
    """Message text as a plain string (some providers return a list of blocks)."""
    content = message.content
    if isinstance(content, list):
        content = "".join(
            part.get("text", "") if isinstance(part, dict) else str(part) for part in content
        )
    return (content or "").strip()


def parse_json(text: str):
    """Pull a JSON object/array out of model output, tolerating code fences and
    chatter around it. Returns None if nothing valid is found."""
    text = re.sub(r"```(?:json)?", "", text or "").strip()
    for opener, closer in (("[", "]"), ("{", "}")):
        start, end = text.find(opener), text.rfind(closer)
        if start != -1 and end > start:
            try:
                return json.loads(text[start : end + 1])
            except json.JSONDecodeError:
                continue
    return None


_URL = re.compile(r"https?://[^\s)\]>\"']+")


def extract_urls(text: str) -> list[str]:
    return [u.rstrip(".,;:") for u in _URL.findall(text or "")]


def number_sources(findings: list[dict]) -> tuple[list[str], list[list[int]]]:
    """Give every distinct URL a number [1], [2], ... across all findings.
    Returns (all_urls, per_finding_numbers)."""
    urls: list[str] = []
    per_finding: list[list[int]] = []
    for finding in findings:
        row = []
        for url in finding["sources"]:
            if url not in urls:
                urls.append(url)
            row.append(urls.index(url) + 1)
        per_finding.append(row)
    return urls, per_finding


def format_notes(findings: list[dict], per_finding: list[list[int]]) -> str:
    blocks = []
    for i, (finding, nums) in enumerate(zip(findings, per_finding), start=1):
        cite = ", ".join(f"[{n}]" for n in nums) if nums else "no usable sources found"
        blocks.append(f"### {i}. {finding['question']}\n{finding['summary']}\nCite as: {cite}")
    return "\n\n".join(blocks)


def _clean_sub_questions(raw, fallback_question: str) -> list[str]:
    """Validate the planner's output; fall back to the original question."""
    if isinstance(raw, list):
        cleaned = []
        for item in raw:
            if isinstance(item, str) and item.strip() and item.strip() not in cleaned:
                cleaned.append(item.strip())
        if cleaned:
            return cleaned[:MAX_SUB_QUESTIONS]
    return [fallback_question]


def _today() -> str:
    return date.today().strftime("%B %d, %Y")


def _describe_tool_call(call: dict, output: str) -> dict:
    """A small, display-friendly record of one tool call: which tool, what it was
    given, and whether it worked."""
    args = call.get("args") or {}
    name = call["name"]
    if name == "web_search":
        ok = output.startswith("Search results for")
        arg = str(args.get("query", ""))
    elif name == "read_webpage":
        ok = output.startswith("Content of ")
        arg = str(args.get("url", ""))
    else:
        ok = not output.startswith(("Tool error", "Unknown tool"))
        arg = ""
    return {"name": name, "arg": arg[:300], "ok": ok}


# ---------------------------------------------------------------------------
# Routing: the two decisions in the graph
# ---------------------------------------------------------------------------

def route_after_research(state: ResearchState) -> str:
    """More sub-questions left? Go around again. Otherwise write the report."""
    return "researcher" if state["current"] < len(state["sub_questions"]) else "writer"


def route_after_critic(state: ResearchState) -> str:
    """Rewrite only if the critic asked AND we haven't used up our revisions.
    drafts counts drafts written, so drafts <= MAX_REVISIONS means a rewrite is allowed."""
    if state["verdict"] == "revise" and state["drafts"] <= MAX_REVISIONS:
        return "writer"
    return "end"


# ---------------------------------------------------------------------------
# The graph
# ---------------------------------------------------------------------------

def build_graph(llm, tools):
    """`llm` needs .invoke(messages) and .bind_tools(tools). `tools` is a list of
    LangChain tools. Both are injected so tests can swap in fakes."""
    tool_map = {t.name: t for t in tools}
    llm_with_tools = llm.bind_tools(tools)

    def planner(state: ResearchState):
        reply = llm.invoke(
            [
                SystemMessage(content=PLANNER_PROMPT.replace("{today}", _today())),
                HumanMessage(content=state["question"]),
            ]
        )
        subs = _clean_sub_questions(parse_json(text_of(reply)), state["question"])
        return {"sub_questions": subs, "current": 0}

    def researcher(state: ResearchState):
        """Answer ONE sub-question: a small tool-calling loop, capped at MAX_TOOL_ROUNDS."""
        sub_question = state["sub_questions"][state["current"]]
        messages = [
            SystemMessage(content=RESEARCHER_PROMPT.replace("{today}", _today())),
            HumanMessage(content=f"Overall topic: {state['question']}\nSub-question: {sub_question}"),
        ]
        seen_urls: set[str] = set()   # every URL the tools really returned
        tools_used: list[dict] = []   # what the researcher actually did, shown in the UI
        gathered: list[str] = []      # raw tool output, kept as plain text for the fallback below

        for _ in range(MAX_TOOL_ROUNDS):
            reply = llm_with_tools.invoke(messages)
            messages.append(reply)
            if not reply.tool_calls:
                break                 # the model is done and has written its findings

            for call in reply.tool_calls:
                tool = tool_map.get(call["name"])
                if tool is None:
                    output = f"Unknown tool '{call['name']}'."
                else:
                    try:
                        output = str(tool.invoke(call["args"]))
                    except Exception as exc:   # a failing tool must not kill the run
                        output = f"Tool error: {exc}"
                gathered.append(f"[{call['name']}] {output}")
                tools_used.append(_describe_tool_call(call, output))
                # Only SUCCESSFUL tool results can make a URL citable. Error messages often
                # repeat the URL the model asked for (even one it invented), so they are ignored.
                if call["name"] == "web_search" and output.startswith("Search results for"):
                    seen_urls.update(extract_urls(output))
                elif call["name"] == "read_webpage" and output.startswith("Content of "):
                    seen_urls.add(str(call["args"].get("url", "")).strip())
                messages.append(ToolMessage(content=output, tool_call_id=call["id"]))
        else:
            # Used every round and the model still wanted more: make it answer now.
            # This call has no tools attached, and some providers (Groq) reject a
            # no-tools request whose history contains tool calls. So start a FRESH
            # prompt and hand over what was gathered as plain text instead.
            notes = "\n\n".join(gathered)[-MAX_NOTES_CHARS:]
            reply = llm.invoke(
                [
                    SystemMessage(content=RESEARCHER_FINAL_PROMPT.replace("{today}", _today())),
                    HumanMessage(
                        content=f"Overall topic: {state['question']}\nSub-question: {sub_question}\n\nGathered material:\n{notes}"
                    ),
                ]
            )

        answer = text_of(reply) or "No findings."
        body, _, source_block = answer.partition("SOURCES:")
        # Keep only URLs the tools actually returned, so a made-up link can't slip in.
        cited = []
        for url in extract_urls(source_block or answer):
            if url in seen_urls and url not in cited:
                cited.append(url)

        finding = {"question": sub_question, "summary": body.strip() or answer, "sources": cited, "tools": tools_used}
        return {"findings": [finding], "current": state["current"] + 1}

    def writer(state: ResearchState):
        urls, per_finding = number_sources(state["findings"])
        prompt = f"Question: {state['question']}\n\nResearch notes:\n{format_notes(state['findings'], per_finding)}"
        if state.get("critique"):
            prompt += (
                f"\n\nA reviewer rejected your previous draft. Fix this:\n{state['critique']}"
                f"\n\nPrevious draft:\n{state['draft']}"
            )
        draft = text_of(llm.invoke([SystemMessage(content=WRITER_PROMPT), HumanMessage(content=prompt)]))

        report = draft
        if urls:   # the Sources list is built by code, so links are always real
            report += "\n\n## Sources\n" + "\n".join(f"[{i}] {u}" for i, u in enumerate(urls, start=1))
        return {"draft": draft, "report": report, "drafts": state["drafts"] + 1}

    def critic(state: ResearchState):
        urls, per_finding = number_sources(state["findings"])
        prompt = (
            f"Question: {state['question']}\n\nResearch notes:\n{format_notes(state['findings'], per_finding)}"
            f"\n\nDraft report:\n{state['draft']}"
        )
        reply = llm.invoke([SystemMessage(content=CRITIC_PROMPT), HumanMessage(content=prompt)])
        data = parse_json(text_of(reply))
        if isinstance(data, dict) and data.get("verdict") in ("pass", "revise"):
            return {"verdict": data["verdict"], "critique": str(data.get("feedback", "")).strip()}
        return {"verdict": "pass", "critique": ""}   # unreadable review: don't loop on it

    graph = StateGraph(ResearchState)
    graph.add_node("planner", planner)
    graph.add_node("researcher", researcher)
    graph.add_node("writer", writer)
    graph.add_node("critic", critic)

    graph.add_edge(START, "planner")
    graph.add_edge("planner", "researcher")
    graph.add_conditional_edges(
        "researcher", route_after_research, {"researcher": "researcher", "writer": "writer"}
    )
    graph.add_edge("writer", "critic")
    graph.add_conditional_edges("critic", route_after_critic, {"writer": "writer", "end": END})

    return graph.compile()


def build_default_graph():
    """The real thing: models from .env plus the real tools. Call load_dotenv() first."""
    from llm import build_llm
    from tools import TOOLS

    return build_graph(build_llm(), TOOLS)


# ---------------------------------------------------------------------------
# Running it and describing progress (shared by the CLI and the web app)
# ---------------------------------------------------------------------------

def stream_research(graph, question: str):
    """Yield (node_name, state_update) each time a node finishes."""
    for chunk in graph.stream(new_state(question), stream_mode="updates", config={"recursion_limit": 60}):
        for node, update in chunk.items():
            yield node, update or {}


def describe_update(node: str, update: dict) -> str:
    """One human-readable line per finished node, for progress display."""
    if node == "planner":
        subs = update.get("sub_questions", [])
        return f"Planned {len(subs)} sub-question(s): " + " | ".join(subs)
    if node == "researcher":
        finding = update["findings"][0]
        return f"Researched: {finding['question']} ({len(finding['sources'])} source(s))"
    if node == "writer":
        return "Wrote a draft report" if update.get("drafts", 1) == 1 else "Rewrote the report after review"
    if node == "critic":
        if update.get("verdict") == "revise":
            return f"Critic wants changes: {update.get('critique', '')}"
        return "Critic approved the report"
    return node


def describe_data(node: str, update: dict) -> dict:
    """Structured version of describe_update, so the UI can draw each stage
    properly instead of parsing a sentence."""
    if node == "planner":
        return {"sub_questions": update.get("sub_questions", [])}
    if node == "researcher":
        finding = update["findings"][0]
        return {
            "question": finding["question"],
            "summary": finding["summary"][:2500],
            "sources": finding["sources"],
            "tools": finding.get("tools", []),
        }
    if node == "writer":
        return {"draft": update.get("drafts", 1), "words": len((update.get("draft") or "").split())}
    if node == "critic":
        return {"verdict": update.get("verdict", "pass"), "feedback": update.get("critique", "")}
    return {}