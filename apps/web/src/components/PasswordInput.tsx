import { useState, type InputHTMLAttributes, type KeyboardEvent } from 'react';

export const PASSWORD_POLICY_HINT =
  '8–20 characters. Avoid your name, email, or common passwords.';

export interface PasswordInputProps extends Omit<InputHTMLAttributes<HTMLInputElement>, 'type'> {
  labelForToggle?: string;
}

/** Accessible password input with visibility toggle and subtle Caps Lock indicator. */
export function PasswordInput({
  className,
  labelForToggle = 'password',
  onKeyDown,
  onKeyUp,
  onBlur,
  ...props
}: PasswordInputProps) {
  const [visible, setVisible] = useState(false);
  const [capsLock, setCapsLock] = useState(false);

  const checkCaps = (event: KeyboardEvent<HTMLInputElement>) => {
    setCapsLock(event.getModifierState('CapsLock'));
  };

  return (
    <div className="password-field">
      <div className="password-input-wrap">
        <input
          {...props}
          type={visible ? 'text' : 'password'}
          className={`input password-input${className ? ` ${className}` : ''}`}
          onKeyDown={(event) => {
            checkCaps(event);
            onKeyDown?.(event);
          }}
          onKeyUp={(event) => {
            checkCaps(event);
            onKeyUp?.(event);
          }}
          onBlur={(event) => {
            setCapsLock(false);
            onBlur?.(event);
          }}
        />
        <button
          type="button"
          className="password-toggle"
          aria-label={visible ? `Hide ${labelForToggle}` : `Show ${labelForToggle}`}
          aria-pressed={visible}
          onClick={() => setVisible((current) => !current)}
        >
          {visible ? 'Hide' : 'Show'}
        </button>
      </div>
      {capsLock && (
        <p className="password-capslock" role="status">
          Caps Lock is on.
        </p>
      )}
    </div>
  );
}
