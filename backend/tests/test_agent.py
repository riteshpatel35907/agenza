import json

from langchain_core.messages import AIMessage
from langchain_core.tools import tool

from agent import (
    MAX_TOOL_ROUNDS,
    build_graph,
    describe_update,
    extract_urls,
    new_state,
    number_sources,
    parse_json,
    stream_research,
)
from helpers import FakeLLM, make_fake_tools, tool_call


def has_tool_result(messages):
    return any(type(m).__name__ == "ToolMessage" for m in messages)


def happy_responder(subs=("What is A?", "What is B?"), critic_verdicts=("pass",)):
    """Planner gives N sub-questions. Researcher searches once, then answers with sources."""
    verdicts = list(critic_verdicts)

    def respond(kind, role, messages):
        if role == "planner":
            return AIMessage(content=json.dumps(list(subs)))
        if role == "researcher":
            sub = messages[1].content.split("Sub-question: ")[1]
            slug = sub.replace(" ", "-")
            if not has_tool_result(messages):
                return tool_call("web_search", {"query": sub})
            return AIMessage(content=f"Facts about {sub}.\nSOURCES:\nhttps://example.com/{slug}")
        if role == "writer":
            return AIMessage(content="# Report\nClaim [1] and claim [2].")
        if role == "critic":
            v = verdicts.pop(0) if len(verdicts) > 1 else verdicts[0]
            return AIMessage(content=json.dumps({"verdict": v, "feedback": "add more detail"}))
        raise AssertionError(role)

    return respond


def run(llm, tools=None, question="compare A and B"):
    graph = build_graph(llm, tools or make_fake_tools())
    return graph, list(stream_research(graph, question))


def test_happy_path_visits_nodes_in_order_and_builds_sources():
    llm = FakeLLM(happy_responder())
    _, events = run(llm)

    assert [n for n, _ in events] == ["planner", "researcher", "researcher", "writer", "critic"]

    final = {}
    for _, update in events:
        final.update(update)
    assert final["verdict"] == "pass"
    assert "## Sources" in final["report"]
    assert "[1] https://example.com/What-is-A?" in final["report"]
    assert "[2] https://example.com/What-is-B?" in final["report"]


def test_researcher_loops_once_per_sub_question():
    llm = FakeLLM(happy_responder(subs=("q one", "q two", "q three")))
    _, events = run(llm)
    assert [n for n, _ in events].count("researcher") == 3
    assert llm.roles().count("planner") == 1


def test_critic_revise_sends_draft_back_once_then_stops():
    llm = FakeLLM(happy_responder(critic_verdicts=("revise",)))   # always says revise
    _, events = run(llm)
    assert llm.roles().count("writer") == 2     # first draft + exactly one rewrite
    assert llm.roles().count("critic") == 2
    assert events[-1][0] == "critic"            # still finishes, doesn't loop forever


def test_critique_is_passed_to_the_rewrite():
    llm = FakeLLM(happy_responder(critic_verdicts=("revise", "pass")))
    run(llm)
    writer_calls = [m for _, role, m in llm.calls if role == "writer"]
    assert len(writer_calls) == 2
    assert "add more detail" not in writer_calls[0][1].content
    assert "add more detail" in writer_calls[1][1].content


def test_bad_planner_output_falls_back_to_original_question():
    def respond(kind, role, messages):
        if role == "planner":
            return AIMessage(content="Sure! Here you go: not json")
        return happy_responder()(kind, role, messages)

    _, events = run(FakeLLM(respond), question="my big question")
    assert events[0][1]["sub_questions"] == ["my big question"]


def test_planner_output_is_capped_and_deduplicated():
    subs = [f"q{i}" for i in range(9)] + ["q0"]
    _, events = run(FakeLLM(happy_responder(subs=subs)))
    assert events[0][1]["sub_questions"] == ["q0", "q1", "q2", "q3", "q4"]


def test_made_up_urls_are_dropped_from_sources():
    def respond(kind, role, messages):
        if role == "researcher":
            if not has_tool_result(messages):
                return tool_call("web_search", {"query": "x"})
            return AIMessage(
                content="Fact.\nSOURCES:\nhttps://example.com/x\nhttps://totally-made-up.example/page"
            )
        return happy_responder(subs=("x",))(kind, role, messages)

    _, events = run(FakeLLM(respond))
    assert events[1][1]["findings"][0]["sources"] == ["https://example.com/x"]


def test_tool_round_limit_forces_an_answer():
    tool_log = []

    def respond(kind, role, messages):
        if role == "researcher":
            if kind == "tools":
                return tool_call("web_search", {"query": "again"}, call_id="loop")   # never stops
            return AIMessage(content="Best effort findings.\nSOURCES:\nhttps://example.com/again")
        return happy_responder(subs=("x",))(kind, role, messages)

    _, events = run(FakeLLM(respond), make_fake_tools(tool_log))
    assert len([c for c in tool_log if c[0] == "web_search"]) == MAX_TOOL_ROUNDS
    finding = events[1][1]["findings"][0]
    assert finding["summary"] == "Best effort findings."
    assert finding["sources"] == ["https://example.com/again"]


def test_failing_and_unknown_tools_do_not_crash_the_run():
    @tool
    def web_search(query: str) -> str:
        """Broken search."""
        raise RuntimeError("boom")

    @tool
    def read_webpage(url: str) -> str:
        """Reader."""
        return "x"

    def respond(kind, role, messages):
        if role == "researcher":
            tool_msgs = [m for m in messages if type(m).__name__ == "ToolMessage"]
            if not tool_msgs:
                return tool_call("web_search", {"query": "x"})
            if len(tool_msgs) == 1:
                return tool_call("does_not_exist", {}, call_id="c2")
            assert "Tool error: boom" in tool_msgs[0].content
            assert "Unknown tool" in tool_msgs[1].content
            return AIMessage(content="Could not find anything.")
        return happy_responder(subs=("x",))(kind, role, messages)

    _, events = run(FakeLLM(respond), [web_search, read_webpage])
    assert events[1][1]["findings"][0]["sources"] == []
    assert events[-1][0] == "critic"


def test_unreadable_critic_output_means_pass_not_loop():
    def respond(kind, role, messages):
        if role == "critic":
            return AIMessage(content="looks fine to me!")
        return happy_responder()(kind, role, messages)

    llm = FakeLLM(respond)
    run(llm)
    assert llm.roles().count("writer") == 1


def test_gemini_style_list_content_is_handled():
    def respond(kind, role, messages):
        if role == "planner":
            return AIMessage(content=[{"type": "text", "text": '["only one"]'}])
        return happy_responder()(kind, role, messages)

    _, events = run(FakeLLM(respond))
    assert events[0][1]["sub_questions"] == ["only one"]


# ---- pure helpers ----------------------------------------------------------

def test_parse_json_variants():
    assert parse_json('["a", "b"]') == ["a", "b"]
    assert parse_json('```json\n{"verdict": "pass"}\n```') == {"verdict": "pass"}
    assert parse_json('Here: ["a"] hope that helps') == ["a"]
    assert parse_json("nothing here") is None
    assert parse_json("") is None


def test_extract_urls_strips_punctuation():
    text = "See (https://a.com/x) and https://b.com/y. Also https://c.com/z,"
    assert extract_urls(text) == ["https://a.com/x", "https://b.com/y", "https://c.com/z"]


def test_number_sources_dedupes_across_findings():
    findings = [
        {"question": "q1", "summary": "s", "sources": ["u1", "u2"]},
        {"question": "q2", "summary": "s", "sources": ["u2", "u3"]},
    ]
    urls, per = number_sources(findings)
    assert urls == ["u1", "u2", "u3"]
    assert per == [[1, 2], [2, 3]]


def test_describe_update_lines():
    assert "Planned 2" in describe_update("planner", {"sub_questions": ["a", "b"]})
    assert "Critic approved" in describe_update("critic", {"verdict": "pass"})
    assert "wants changes" in describe_update("critic", {"verdict": "revise", "critique": "fix"})
    assert "Rewrote" in describe_update("writer", {"drafts": 2})


def test_new_state_is_clean():
    s = new_state("  hello  ")
    assert s["question"] == "hello" and s["findings"] == [] and s["drafts"] == 0

def test_forced_final_answer_gets_clean_text_not_tool_history():
    """Regression: Groq rejects a no-tools request whose history contains tool calls
    ('Tool choice is none, but model called a tool'). The forced final answer must
    be a fresh prompt containing the gathered material as plain text."""
    plain_prompts = []

    def respond(kind, role, messages):
        if role == "researcher":
            if kind == "tools":
                return tool_call("web_search", {"query": "again"}, call_id="loop")   # never stops
            plain_prompts.append(messages)
            return AIMessage(content="Best effort findings.\nSOURCES:\nhttps://example.com/again")
        return happy_responder(subs=("x",))(kind, role, messages)

    _, events = run(FakeLLM(respond))

    assert len(plain_prompts) == 1
    sent = plain_prompts[0]
    assert not any(type(m).__name__ == "ToolMessage" for m in sent)
    assert not any(getattr(m, "tool_calls", None) for m in sent)
    assert "https://example.com/again" in sent[-1].content      # gathered material is passed as text
    assert "do not try to call" in sent[0].content.lower()      # and the model is told no tools exist
    assert events[1][1]["findings"][0]["sources"] == ["https://example.com/again"]


def test_url_from_a_failed_page_read_is_not_a_valid_source():
    """A URL the model invented and tried to read (read fails) must not become a citation."""
    from langchain_core.tools import tool

    @tool
    def web_search(query: str) -> str:
        """Search."""
        return "No results found."

    @tool
    def read_webpage(url: str) -> str:
        """Reader that always fails."""
        return f"Could not read {url}: boom"

    def respond(kind, role, messages):
        if role == "researcher":
            if not has_tool_result(messages):
                return tool_call("read_webpage", {"url": "https://invented.example/page"})
            return AIMessage(content="Fact.\nSOURCES:\nhttps://invented.example/page")
        return happy_responder(subs=("x",))(kind, role, messages)

    _, events = run(FakeLLM(respond), [web_search, read_webpage])
    assert events[1][1]["findings"][0]["sources"] == []