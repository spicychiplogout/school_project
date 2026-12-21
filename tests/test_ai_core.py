import unittest

from core.modules.ai_core import AICore


class AICoreTests(unittest.IsolatedAsyncioTestCase):
    async def test_warns_when_profile_missing_for_experience_question(self) -> None:
        ai = AICore()
        result = await ai.analyze(
            {
                "utterance": {"text": "Расскажите о вашем проекте", "intelligible": True},
                "screen": None,
                "profile": {"role": "", "skills": [], "projects": []},
                "dialogue_history": [],
            }
        )
        self.assertEqual(result["kind"], "warning")
        self.assertTrue(result["warnings"])
        self.assertIn("профил", result["text"].lower())

    async def test_uses_profile_when_available(self) -> None:
        ai = AICore()
        result = await ai.analyze(
            {
                "utterance": {"text": "Расскажите о вашем проекте", "intelligible": True},
                "screen": None,
                "profile": {
                    "role": "Python Developer",
                    "skills": ["Python", "AsyncIO"],
                    "projects": ["AI Interview Helper"],
                },
                "dialogue_history": [],
            }
        )
        self.assertEqual(result["kind"], "plan")
        self.assertIn("AI Interview Helper", result["text"])

    async def test_warns_on_unintelligible_speech_and_ambiguous_question(self) -> None:
        ai = AICore()
        unintelligible = await ai.analyze(
            {"utterance": {"text": "...", "intelligible": False}, "screen": None}
        )
        self.assertEqual(unintelligible["kind"], "warning")

        ambiguous = await ai.analyze(
            {
                "utterance": {"text": "Почему?", "intelligible": True},
                "screen": None,
                "dialogue_history": [{"text": "Почему?"}],
            }
        )
        self.assertEqual(ambiguous["kind"], "warning")

    async def test_generates_step_by_step_solution_for_code_task(self) -> None:
        ai = AICore()
        result = await ai.analyze(
            {
                "utterance": {"text": "Найдите ошибку в этом коде", "intelligible": True},
                "screen": {"text": "for i in range(len(arr)): print(arr[i+1])"},
                "profile": {},
                "dialogue_history": [],
            }
        )
        self.assertEqual(result["kind"], "solution")
        self.assertGreaterEqual(len(result["points"]), 3)


if __name__ == "__main__":
    unittest.main()
