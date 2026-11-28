"""Failures that the application can present with a specific recovery action."""


class SchemaClarificationRequired(ValueError):
    def __init__(self, filename: str, column: str):
        self.filename = filename
        self.column = column
        super().__init__(f"{filename}: confirm role/unit of column {column!r}.")
