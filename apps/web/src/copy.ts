// Shared action labels and confirmation title conventions for UI copy.

export const ACTION_LABELS = {
  add: 'Add',
  save: 'Save',
  saveChanges: 'Save changes',
  cancel: 'Cancel',
  edit: 'Edit',
  remove: 'Remove',
  delete: 'Delete',
  deletePermanently: 'Delete permanently',
  archive: 'Archive',
  viewDetails: 'View details',
} as const;

/** Standard add action label: "Add asset", "Add loan", "Add policy". */
export function addActionLabel(noun: string): string {
  return `${ACTION_LABELS.add} ${noun}`;
}

/** Standard remove action label for detachable entries, attachments and saved views. */
export function removeActionLabel(noun: string): string {
  return `${ACTION_LABELS.remove} ${noun}`;
}

/** Standard destructive delete action label: "Delete loan permanently". */
export function deletePermanentlyActionLabel(noun: string): string {
  return `${ACTION_LABELS.delete} ${noun} permanently`;
}

/** Standard destructive confirmation title: "Delete loan permanently?". */
export function deletePermanentlyTitle(name: string): string {
  return `${ACTION_LABELS.delete} ${name} permanently?`;
}

/** Standard remove confirmation title: "Remove view “Household”?". */
export function removeTitle(subject: string): string {
  return `${ACTION_LABELS.remove} ${subject}?`;
}

/** Standard remove confirmation title for an entry in the current context. */
export function removeThisTitle(noun: string): string {
  return `${ACTION_LABELS.remove} this ${noun}?`;
}

/** Standard reversible archive confirmation title: "Archive Home?". */
export function archiveTitle(name: string): string {
  return `${ACTION_LABELS.archive} ${name}?`;
}
