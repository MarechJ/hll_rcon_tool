const durationLabel = (seconds) => {
  for (const [unit, size] of [
    ["day", 86400],
    ["hour", 3600],
    ["minute", 60],
    ["second", 1],
  ]) {
    if (seconds % size === 0) {
      const count = seconds / size;
      return `${count} ${unit}${count === 1 ? "" : "s"}`;
    }
  }
};

export function describeVipListDuration(list) {
  const seconds = list.default_expiration_seconds;
  if (list.is_imported) {
    if (seconds == null)
      return {
        label: "Expiration: from partner",
        description:
          "Use the partner’s expiration dates. Changes apply on the next partner synchronization.",
      };
    if (seconds === 0)
      return {
        label: "Expiration: indefinite while shared",
        description:
          "VIP has no local expiration while the player remains in the partner feed. Partner removals can still deactivate the membership. Changes apply on the next partner synchronization.",
      };
    return {
      label: `Expiration cap: ${durationLabel(seconds)}`,
      description: `Partner expirations are capped at ${durationLabel(
        seconds
      )} from first import. Refreshing the feed does not restart that duration. Changes apply on the next partner synchronization.`,
    };
  }
  const existing =
    "Changing the list default does not change existing records.";
  if (seconds == null)
    return {
      label: "New VIPs: no default duration",
      description: `No list default is configured. Choose an expiration for each record; if none is supplied, the record will be indefinite. ${existing}`,
    };
  if (seconds === 0)
    return {
      label: "New VIPs: indefinite",
      description: `Never expires explicitly defaults new records to indefinite VIP. You can still supply an expiration for an individual record. ${existing}`,
    };
  return {
    label: `New VIPs: ${durationLabel(seconds)}`,
    description: `New records default to ${durationLabel(
      seconds
    )} from entry unless you supply an expiration. ${existing}`,
  };
}
