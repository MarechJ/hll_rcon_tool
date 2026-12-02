import RecordGuideDialog from "./RecordGuideDialog";
import guide from "@/content/vip-help.md?raw";

export default function VipGuideDialog({ onClose }) {
  return (
    <RecordGuideDialog
      onClose={onClose}
      title="How VIP works"
      content={guide}
      guideId="vip-guide"
    />
  );
}
