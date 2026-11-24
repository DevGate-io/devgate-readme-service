import pytest

from app.application.services.generation import LlmReadmeWriter, ReadmePromptBuilder
from app.application.services.generation.aborts import StepFailed
from app.application.services.generation.prompts import PreparedPrompt
from app.application.services.generation.resolvers import ResolvedProvider, ResolvedTemplate
from app.domain.content import MarkdownLimits, MarkdownValidator
from app.domain.errors import LlmError
from app.domain.value_objects import LlmConfig

SECTIONS = ["О проекте", "Быстрый старт"]
CONFIG = LlmConfig(kind="ollama", base_url="http://ollama", model="qwen")
PROVIDER = ResolvedProvider(config=CONFIG, provider_id=None, provider_name="env", source="env")
TEMPLATE = ResolvedTemplate(
    content="",
    name="builtin",
    required_sections=SECTIONS,
    language="ru",
    template_id=None,
    source="builtin",
)


def _valid_readme(title: str = "Payments API") -> str:
    return (
        f"# {title}\n\n"
        + "Сервис обрабатывает платежи и хранит историю транзакций для внутренних команд. " * 3
        + "\n\n## О проекте\n\nВнутренний сервис платежей.\n\n"
        + "## Быстрый старт\n\n```bash\nmake run\n```\n"
    )


INVALID_README = "# Payments API\n\nкоротко, без секций\n"


class ScriptedLlm:
    """Replays ``responses`` in order; exceptions are raised."""

    def __init__(self, *responses: str | Exception) -> None:
        self._responses = list(responses)
        self.users: list[str] = []

    async def chat(self, config: LlmConfig, system: str, user: str) -> str:
        self.users.append(user)
        item = self._responses.pop(0)
        if isinstance(item, Exception):
            raise item
        return item

    async def ping(self, config: LlmConfig) -> tuple[bool, str | None]:
        return True, None


def _writer(llm: ScriptedLlm) -> LlmReadmeWriter:
    return LlmReadmeWriter(
        llm,  # type: ignore[arg-type]
        MarkdownValidator(MarkdownLimits(200, 50_000)),
        ReadmePromptBuilder(),
    )


def _prompt(user: str = "context") -> PreparedPrompt:
    return PreparedPrompt(
        system="system", user=user, hash=ReadmePromptBuilder().hash(user, CONFIG)
    )


# ---- cache key ------------------------------------------------------------------------


def test_prompt_hash_is_stable_and_scoped_to_provider_and_model() -> None:
    builder = ReadmePromptBuilder()
    base = builder.hash("user", CONFIG)

    assert builder.hash("user", CONFIG) == base
    assert builder.hash("other user", CONFIG) != base
    assert builder.hash("user", LlmConfig(kind="openai", base_url="x", model="qwen")) != base
    assert builder.hash("user", LlmConfig(kind="ollama", base_url="x", model="llama")) != base
    # base URL and API key are deliberately not part of the key
    assert builder.hash("user", LlmConfig(kind="ollama", base_url="y", model="qwen")) == base


def test_prompt_hash_changes_with_prompt_version_and_system_prompt() -> None:
    base = ReadmePromptBuilder().hash("user", CONFIG)

    assert ReadmePromptBuilder(version="other").hash("user", CONFIG) != base
    assert ReadmePromptBuilder(system_prompt="different").hash("user", CONFIG) != base


# ---- cache hit / miss -----------------------------------------------------------------


@pytest.mark.asyncio
async def test_cache_miss_calls_llm_and_stores_response(container) -> None:
    llm = ScriptedLlm(_valid_readme())
    prompt = _prompt()

    async with container.uow_factory() as uow:
        draft = await _writer(llm).write(uow, prompt, PROVIDER, TEMPLATE)
        await uow.commit()

    assert draft.cached is False
    assert draft.content.startswith("# Payments API")
    assert len(llm.users) == 1

    async with container.uow_factory() as uow:
        assert await uow.llm_cache.get(prompt.hash) == draft.content


@pytest.mark.asyncio
async def test_cache_hit_skips_llm(container) -> None:
    prompt = _prompt()
    async with container.uow_factory() as uow:
        await uow.llm_cache.put(prompt.hash, CONFIG, _valid_readme("From cache"))
        await uow.commit()

    llm = ScriptedLlm()  # any call would pop from an empty list and fail the test
    async with container.uow_factory() as uow:
        draft = await _writer(llm).write(uow, prompt, PROVIDER, TEMPLATE)

    assert draft.cached is True
    assert draft.content.startswith("# From cache")
    assert llm.users == []


@pytest.mark.asyncio
async def test_second_identical_request_is_served_from_cache(container) -> None:
    llm = ScriptedLlm(_valid_readme())
    prompt = _prompt()

    async with container.uow_factory() as uow:
        first = await _writer(llm).write(uow, prompt, PROVIDER, TEMPLATE)
        await uow.commit()
    async with container.uow_factory() as uow:
        second = await _writer(llm).write(uow, prompt, PROVIDER, TEMPLATE)

    assert (first.cached, second.cached) == (False, True)
    assert len(llm.users) == 1


@pytest.mark.asyncio
async def test_cached_response_that_no_longer_validates_is_regenerated(container) -> None:
    prompt = _prompt()
    async with container.uow_factory() as uow:
        await uow.llm_cache.put(prompt.hash, CONFIG, INVALID_README)
        await uow.commit()

    llm = ScriptedLlm(_valid_readme("Fresh"))
    async with container.uow_factory() as uow:
        draft = await _writer(llm).write(uow, prompt, PROVIDER, TEMPLATE)
        await uow.commit()

    assert draft.cached is False
    assert draft.content.startswith("# Fresh")
    assert len(llm.users) == 1
    async with container.uow_factory() as uow:
        assert (await uow.llm_cache.get(prompt.hash) or "").startswith("# Fresh")


# ---- validation, repair, failure ------------------------------------------------------


@pytest.mark.asyncio
async def test_invalid_answer_is_repaired_once(container) -> None:
    llm = ScriptedLlm(INVALID_README, _valid_readme("Repaired"))

    async with container.uow_factory() as uow:
        draft = await _writer(llm).write(uow, _prompt(), PROVIDER, TEMPLATE)

    assert draft.content.startswith("# Repaired")
    assert len(llm.users) == 2
    assert "repair_readme" in llm.users[1]
    assert "validationError" in llm.users[1]


@pytest.mark.asyncio
async def test_markdown_code_fence_wrapper_is_not_accepted_as_is(container) -> None:
    wrapped = "```markdown\n" + _valid_readme() + "```"
    llm = ScriptedLlm(wrapped, _valid_readme())

    async with container.uow_factory() as uow:
        draft = await _writer(llm).write(uow, _prompt(), PROVIDER, TEMPLATE)

    assert not draft.content.lstrip().startswith("```")
    assert len(llm.users) == 2


@pytest.mark.asyncio
async def test_failed_repair_is_validation_failed_and_not_cached(container) -> None:
    llm = ScriptedLlm(INVALID_README, INVALID_README)
    prompt = _prompt()

    async with container.uow_factory() as uow:
        with pytest.raises(StepFailed) as exc:
            await _writer(llm).write(uow, prompt, PROVIDER, TEMPLATE)
        assert await uow.llm_cache.get(prompt.hash) is None

    assert exc.value.reason == "validation_failed"
    assert len(llm.users) == 2  # exactly one repair attempt


@pytest.mark.asyncio
async def test_llm_outage_is_llm_failed(container) -> None:
    llm = ScriptedLlm(LlmError("ollama request timed out", retryable=True))

    async with container.uow_factory() as uow:
        with pytest.raises(StepFailed) as exc:
            await _writer(llm).write(uow, _prompt(), PROVIDER, TEMPLATE)

    assert exc.value.reason == "llm_failed"
    assert "timed out" in str(exc.value)


@pytest.mark.asyncio
async def test_llm_outage_during_repair_is_validation_failed(container) -> None:
    llm = ScriptedLlm(INVALID_README, LlmError("ollama unreachable"))

    async with container.uow_factory() as uow:
        with pytest.raises(StepFailed) as exc:
            await _writer(llm).write(uow, _prompt(), PROVIDER, TEMPLATE)

    assert exc.value.reason == "validation_failed"


@pytest.mark.asyncio
async def test_answer_with_secret_is_rejected(container) -> None:
    leaked = _valid_readme() + "\nAPI_KEY=ghp_abcdefghijklmnopqrstuvwxyz0123456789\n"
    llm = ScriptedLlm(leaked, leaked)

    async with container.uow_factory() as uow:
        with pytest.raises(StepFailed) as exc:
            await _writer(llm).write(uow, _prompt(), PROVIDER, TEMPLATE)

    assert exc.value.reason == "validation_failed"
