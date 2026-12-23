class CommuniktorError(Exception):
    """What the API refused, or no answer at all.

    ``status`` is the one of the HTTP answer, 0 when there was none: 400 refused
    (the message says why), 401 wrong key or number, 402 not enough credit, 404
    not found, 422 a value is missing or wrong, 429 too many requests.

    ``uncertain`` is true when the request may have been taken all the same:
    check before you send it again. When false, nothing was done.
    """

    def __init__(self, message: str, status: int = 0, *, uncertain: bool | None = None) -> None:
        super().__init__(message)
        self.message = message
        self.status = status
        if uncertain is None:
            # A 503 comes before anything is done; the other failures of a server can come after.
            uncertain = 0 < status < 400 or status == 408 or (status >= 500 and status != 503)
        self.uncertain = uncertain


class SignatureError(Exception):
    """An event that does not come from Communiktor, or is too old."""
