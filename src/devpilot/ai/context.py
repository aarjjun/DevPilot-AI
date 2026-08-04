from devpilot.schemas.repository_intelligence import RetrievedRepositoryContext


class RepositoryContextManager:
    """Bound retrieved repository context before it enters an AI prompt."""

    def __init__(self, *, max_chars: int = 18_000, max_contexts: int = 8) -> None:
        self._max_chars = max_chars
        self._max_contexts = max_contexts

    def select(
        self,
        contexts: list[RetrievedRepositoryContext],
    ) -> list[RetrievedRepositoryContext]:
        selected: list[RetrievedRepositoryContext] = []
        used_chars = 0
        for context in contexts[: self._max_contexts]:
            next_size = len(context.content)
            if selected and used_chars + next_size > self._max_chars:
                break
            if next_size > self._max_chars:
                selected.append(
                    context.model_copy(update={"content": context.content[: self._max_chars]})
                )
                break
            selected.append(context)
            used_chars += next_size
        return selected

    @staticmethod
    def render(contexts: list[RetrievedRepositoryContext]) -> str:
        if not contexts:
            return "No repository context was supplied."
        return "\n\n".join(
            (
                f"Source: {context.path.as_posix()}:{context.start_line}-{context.end_line}\n"
                f"{context.content}"
            )
            for context in contexts
        )
