// Pure extraction helpers for REST error bodies. Kept separate from api.ts so Node tests can
// exercise envelope/legacy/OAuth parsing without a DOM. Supports the primary structured
// envelope `{ error: { code, message, details, request_id } }` and falls back to legacy
// `{ detail }`, OAuth `{ error: "code", error_description }`, and plain text/HTML callers.

function formatDetailItem(item: unknown): string {
  if (item && typeof item === 'object') {
    const record = item as { loc?: unknown; msg?: unknown };
    const loc = Array.isArray(record.loc)
      ? record.loc
          .filter((part) => part !== 'body')
          .map(String)
          .join('.')
      : '';
    const msg = typeof record.msg === 'string' ? record.msg : 'Invalid value';
    return loc ? `${loc}: ${msg}` : msg;
  }
  if (typeof item === 'string') return item;
  if (item === null || item === undefined) return '';
  return String(item);
}

export function formatErrorDetails(details: unknown): string {
  if (typeof details === 'string') return details.trim();
  if (Array.isArray(details)) {
    return details
      .map(formatDetailItem)
      .map((part) => part.trim())
      .filter(Boolean)
      .join('. ');
  }
  return '';
}

function combinedMessage(message: string, details: string): string {
  const cleanMessage = message.trim();
  if (!cleanMessage) return details;
  if (!details || details === cleanMessage) return cleanMessage;
  return `${cleanMessage.replace(/[.!?]+$/, '')}: ${details}`;
}

export function extractApiErrorText(body: unknown, fallback: string): string {
  if (body && typeof body === 'object') {
    const record = body as {
      error?: unknown;
      error_description?: unknown;
      detail?: unknown;
    };
    if (record.error && typeof record.error === 'object') {
      const envelope = record.error as { message?: unknown; details?: unknown };
      const message = typeof envelope.message === 'string' ? envelope.message.trim() : '';
      const details = formatErrorDetails(envelope.details);
      if (message || details) return combinedMessage(message, details);
    } else if (typeof record.error === 'string' && record.error.trim()) {
      const description =
        typeof record.error_description === 'string' ? record.error_description.trim() : '';
      return description || record.error.trim();
    }
    if ('detail' in record) {
      const detail = record.detail;
      if (typeof detail === 'string' && detail.trim()) return detail.trim();
      const formatted = formatErrorDetails(detail);
      if (formatted) return formatted;
    }
  }
  return fallback;
}
