import test from 'node:test';
import assert from 'node:assert/strict';
import { formatErrorDetails, extractApiErrorText } from '../src/apiError.ts';
import { ApiError, errorMessage } from '../src/api.ts';

test('structured error envelope extracts message and validation details', () => {
  const body = {
    error: {
      code: 'validation_error',
      message: 'Request validation failed',
      details: [
        { type: 'string_too_short', loc: ['body', 'password'], msg: 'String should have at least 12 characters' },
        { type: 'missing', loc: ['body', 'email'], msg: 'Field required' },
      ],
      request_id: 'req_abc123',
    },
    detail: [{}, {}],
  };
  assert.equal(
    extractApiErrorText(body, 'fallback'),
    'Request validation failed: password: String should have at least 12 characters. email: Field required',
  );
  assert.equal(
    formatErrorDetails([{ loc: ['body'], msg: 'Whole body invalid' }]),
    'Whole body invalid',
  );
});

test('structured error envelope handles message-only, details-only and string details', () => {
  assert.equal(
    extractApiErrorText(
      {
        error: {
          code: 'not_found',
          message: 'asset not found',
          details: null,
          request_id: 'req_1',
        },
        detail: 'asset not found',
      },
      'fallback',
    ),
    'asset not found',
  );
  assert.equal(
    extractApiErrorText(
      {
        error: {
          code: 'domain_error',
          message: '',
          details: 'Details only',
          request_id: 'req_2',
        },
        detail: 'Details only',
      },
      'fallback',
    ),
    'Details only',
  );
  assert.equal(
    extractApiErrorText(
      {
        error: {
          code: 'domain_error',
          message: 'Request failed.',
          details: 'More info',
          request_id: 'req_3',
        },
      },
      'fallback',
    ),
    'Request failed: More info',
  );
});

test('legacy detail string and validation list fallback remain supported', () => {
  assert.equal(
    extractApiErrorText({ detail: 'Registration is closed' }, 'fallback'),
    'Registration is closed',
  );
  assert.equal(
    extractApiErrorText(
      {
        detail: [
          { loc: ['body', 'email'], msg: 'value is not a valid email address' },
          { msg: 'Other issue' },
        ],
      },
      'fallback',
    ),
    'email: value is not a valid email address. Other issue',
  );
});

test('OAuth string error and plain/unknown bodies keep fallback behavior', () => {
  assert.equal(
    extractApiErrorText(
      { error: 'invalid_request', error_description: 'PKCE is required' },
      'fallback',
    ),
    'PKCE is required',
  );
  assert.equal(
    extractApiErrorText({ error: 'access_denied' }, 'fallback'),
    'access_denied',
  );
  assert.equal(extractApiErrorText('<html>Bad gateway</html>', 'fallback'), 'fallback');
  assert.equal(extractApiErrorText(null, 'fallback'), 'fallback');
  assert.equal(extractApiErrorText({}, 'fallback'), 'fallback');
});

test('errorMessage preserves 429 Retry-After formatting and envelope messages', () => {
  const limited = new ApiError(429, 'Too many requests. Try again later.', 65);
  assert.equal(errorMessage(limited), 'Too many requests. Try again in 2 minutes.');
  const envelopeDetail = extractApiErrorText(
    {
      error: {
        code: 'domain_error',
        message: 'Current password is incorrect',
        details: null,
        request_id: 'req_9',
      },
      detail: 'Current password is incorrect',
    },
    'fallback',
  );
  const domain = new ApiError(400, envelopeDetail);
  assert.equal(errorMessage(domain), 'Current password is incorrect');
});
