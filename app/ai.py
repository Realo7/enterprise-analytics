"""Provider boundary: keep external calls disabled until data authorization is configured."""
from typing import Protocol


class StructureProvider(Protocol):
    def suggest(self, redacted_structure: dict) -> dict: ...


class UnconfiguredProvider:
    def suggest(self, redacted_structure: dict) -> dict:
        raise RuntimeError('LLM未配置：需先确认供应商、脱敏范围和客户授权')
