def job(id, company="X"):
    return {
        "id": id,
        "title": f"T{id}",
        "company": company,
        "location": "Timișoara",
        "url": f"u{id}",
    }


class FakeGroq:
    """Stands in for groq.Groq: each create() pops the next response (or raises it)."""

    def __init__(self, responses):
        from types import SimpleNamespace

        self._responses = list(responses)
        self.calls: list[dict] = []
        self._ns = SimpleNamespace
        self.chat = SimpleNamespace(completions=SimpleNamespace(create=self._create))

    def _create(self, **kwargs):
        self.calls.append(kwargs)
        item = self._responses.pop(0)
        if isinstance(item, Exception):
            raise item
        message = self._ns(content=item)
        return self._ns(choices=[self._ns(message=message)])


def fake_groq(*responses) -> FakeGroq:
    return FakeGroq(responses)
