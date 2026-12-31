import { ConfirmDialog } from "@/components/ui/dialog";
import { aiNotice, useAiQuestion } from "./aiNotice";

/** The question `confirmAiSkill` asks. */
export function AiNoticeDialog() {
  const question = useAiQuestion();
  if (!question) return null;
  return (
    <ConfirmDialog
      open
      onOpenChange={(open) => !open && question.answer(false)}
      title="Send this email to an AI?"
      description={`When you run a skill, ${aiNotice(question.service, question.passesOn)}. Winnowbox doesn't save the answer. You are asked this once on this browser.`}
      confirmLabel="Run the skill"
      tone="primary"
      onConfirm={() => question.answer(true)}
    />
  );
}
