"""AI / Reasoning Core: analyzes multimodal context and generates structured hints."""

from __future__ import annotations

import time
from dataclasses import dataclass, field
from typing import Any, Protocol


@dataclass(frozen=True, slots=True)
class LLMResponse:
    kind: str  # "plan" | "solution" | "explanation" | "warning"
    text: str
    points: list[str] = field(default_factory=list)
    input_tokens: int = 0
    output_tokens: int = 0
    warnings: list[str] = field(default_factory=list)


class LLMBackend(Protocol):
    async def generate(self, request: dict[str, Any]) -> LLMResponse: ...


class HeuristicLLMBackend:
    """Offline rule-based backend for structured hints, code tasks, and tests."""

    async def generate(self, request: dict[str, Any]) -> LLMResponse:
        question = str(request.get("question", "")).strip()
        screen_text = str(request.get("screen_text", "")).strip()
        profile = request.get("profile") or {}
        history = request.get("dialogue_history") or []
        q_lower = question.lower()

        prompt_tokens = max(1, (len(question) + len(screen_text)) // 4)

        # Experience / project question
        if any(kw in q_lower for kw in ("проект", "опыт", "расскажи о себе", "project", "experience")):
            projects = profile.get("projects") or []
            skills = profile.get("skills") or []
            if not projects and not skills:
                warning = (
                    "В профиле недостаточно данных о ваших проектах и навыках. "
                    "Дополните ответ примером из личного опыта (цель → действия → результат)."
                )
                return LLMResponse(
                    kind="warning",
                    text=warning,
                    points=[
                        "Цель проекта / задачи",
                        "Ваши конкретные действия и технологии",
                        "Измеримый результат",
                    ],
                    input_tokens=prompt_tokens,
                    output_tokens=45,
                    warnings=[warning],
                )
            points = [
                f"Роль: {profile.get('role') or 'укажите вашу роль'}",
                f"Ключевые навыки: {', '.join(skills[:5])}" if skills else "Навыки: укажите стек",
                f"Опора на проект: {projects[0]}" if projects else "Приведите свой проект",
                "Структура ответа: Цель → Действия → Результат",
            ]
            return LLMResponse(
                kind="plan",
                text="\n".join(f"• {p}" for p in points),
                points=points,
                input_tokens=prompt_tokens,
                output_tokens=55,
            )

        # Coding / test task or code explanation on screen
        if screen_text and any(
            kw in q_lower
            for kw in ("код", "ошибк", "задач", "реши", "объясни", "code", "error", "bug", "line", "строк")
        ):
            points = [
                "Шаг 1: Проверить входные данные и граничные условия в фрагменте на экране.",
                "Шаг 2: Проследить состояние переменных и поток выполнения.",
                "Шаг 3: Предложить исправление / оптимальный алгоритм и оценить сложность.",
            ]
            return LLMResponse(
                kind="solution",
                text="\n".join(points),
                points=points,
                input_tokens=prompt_tokens,
                output_tokens=60,
            )

        # Follow-up question with dialogue history
        if len(history) > 1 and any(
            kw in q_lower for kw in ("подробнее", "почему", "уточни", "explain", "why", "more")
        ):
            prev = history[-2].get("text", "")
            points = [
                f"Связь с предыдущим вопросом: «{prev[:60]}»",
                "Дайте краткое определение и ключевой пример.",
                "Укажите компромиссы или ограничения подхода.",
            ]
            return LLMResponse(
                kind="explanation",
                text="\n".join(f"• {p}" for p in points),
                points=points,
                input_tokens=prompt_tokens,
                output_tokens=48,
            )

        # General / theory question
        points = [
            "Краткое определение термина / концепции",
            "Принцип работы или ключевые свойства",
            "Практический пример применения",
        ]
        return LLMResponse(
            kind="plan",
            text="\n".join(f"• {p}" for p in points),
            points=points,
            input_tokens=prompt_tokens,
            output_tokens=40,
        )


class AICore:
    """Validates multimodal input quality and produces hints via an LLMBackend."""

    def __init__(self, backend: LLMBackend | None = None) -> None:
        self._backend = backend or HeuristicLLMBackend()

    async def analyze(self, context: dict[str, Any]) -> dict[str, Any]:
        started = time.perf_counter()
        utterance = context.get("utterance") or {}
        screen = context.get("screen") or {}
        profile = context.get("profile") or {}
        history = context.get("dialogue_history") or []

        question = str(utterance.get("text", "")).strip()
        screen_text = str(screen.get("text", "")).strip()
        warnings: list[str] = []

        # 1. Unintelligible speech check
        if utterance and not utterance.get("intelligible", True):
            msg = utterance.get("warning") or "Речь интервьюера неразборчива."
            warnings.append(msg)
            return self._build_payload(
                kind="warning",
                text=msg,
                points=[],
                warnings=warnings,
                latency_ms=self._elapsed_ms(started),
                input_tokens=0,
                output_tokens=0,
            )

        # 2. Unreadable screen check
        if screen.get("unreadable"):
            msg = "Текст на экране нечитаем. Проверьте разрешение или выбранную область."
            warnings.append(msg)
            return self._build_payload(
                kind="warning",
                text=msg,
                points=[],
                warnings=warnings,
                latency_ms=self._elapsed_ms(started),
                input_tokens=0,
                output_tokens=0,
            )

        # 3. Ambiguous / empty question check
        if not question and not screen_text:
            msg = "Недостаточно данных: вопрос и экран пусты."
            warnings.append(msg)
            return self._build_payload(
                kind="warning",
                text=msg,
                points=[],
                warnings=warnings,
                latency_ms=self._elapsed_ms(started),
                input_tokens=0,
                output_tokens=0,
            )

        if question and len(question.split()) <= 2 and not screen_text and len(history) <= 1:
            msg = f"Вопрос «{question}» неоднозначен — уточните контекст у интервьюера."
            warnings.append(msg)
            return self._build_payload(
                kind="warning",
                text=msg,
                points=["Попросите уточнить формулировку вопроса"],
                warnings=warnings,
                latency_ms=self._elapsed_ms(started),
                input_tokens=0,
                output_tokens=0,
            )

        response = await self._backend.generate(
            {
                "question": question,
                "screen_text": screen_text,
                "profile": profile,
                "dialogue_history": history,
            }
        )
        all_warnings = warnings + list(response.warnings)
        return self._build_payload(
            kind=response.kind,
            text=response.text,
            points=list(response.points),
            warnings=all_warnings,
            latency_ms=self._elapsed_ms(started),
            input_tokens=response.input_tokens,
            output_tokens=response.output_tokens,
        )

    @staticmethod
    def _elapsed_ms(started: float) -> int:
        return max(1, int((time.perf_counter() - started) * 1000))

    @staticmethod
    def _build_payload(
        *,
        kind: str,
        text: str,
        points: list[str],
        warnings: list[str],
        latency_ms: int,
        input_tokens: int,
        output_tokens: int,
    ) -> dict[str, Any]:
        return {
            "kind": kind,
            "text": text,
            "points": points,
            "warnings": warnings,
            "latency_ms": latency_ms,
            "usage": {
                "input_tokens": input_tokens,
                "output_tokens": output_tokens,
                "total_tokens": input_tokens + output_tokens,
            },
            "timestamp": time.time(),
        }
