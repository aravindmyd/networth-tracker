import {
  useEffect,
  useRef,
  useState,
  type ChangeEvent,
  type ReactNode,
  type RefObject,
} from 'react';
import { IconCamera, IconUpload } from './icons';

export type UploadSource = 'camera' | 'picker';

export function useCameraAvailable(): boolean {
  const [available, setAvailable] = useState(false);

  useEffect(() => {
    let cancelled = false;
    async function detect() {
      if (typeof navigator === 'undefined' || !navigator.mediaDevices?.enumerateDevices) return;
      try {
        const devices = await navigator.mediaDevices.enumerateDevices();
        if (!cancelled) setAvailable(devices.some((device) => device.kind === 'videoinput'));
      } catch {
        // Keep the file picker only when camera capability detection is blocked.
      }
    }
    void detect();
    return () => {
      cancelled = true;
    };
  }, []);

  return available;
}

/**
 * Shared camera capture and file picker actions. The camera action uses a separate
 * `capture="environment"` input so mobile browsers open the rear camera, while the picker keeps
 * the existing accepted types and multiple selection behaviour.
 */
export function CameraUploadActions({
  pickerId,
  cameraId,
  pickerAccept,
  multiple = false,
  pickerLabel,
  pickerAriaLabel,
  cameraAriaLabel = 'Take photo with camera',
  busy = false,
  disabled = false,
  busyLabel = 'Uploading…',
  hintId,
  hint,
  pickerIcon,
  className,
  onFiles,
  cameraInputRef,
}: {
  pickerId: string;
  cameraId: string;
  pickerAccept: string;
  multiple?: boolean;
  pickerLabel: ReactNode;
  pickerAriaLabel: string;
  cameraAriaLabel?: string;
  busy?: boolean;
  disabled?: boolean;
  busyLabel?: string;
  hintId?: string;
  hint?: ReactNode;
  pickerIcon?: ReactNode;
  className?: string;
  onFiles: (files: File[], source: UploadSource) => void;
  cameraInputRef?: RefObject<HTMLInputElement | null>;
}) {
  const cameraAvailable = useCameraAvailable();
  const localCameraRef = useRef<HTMLInputElement>(null);
  const pickerRef = useRef<HTMLInputElement>(null);
  const cameraButtonRef = useRef<HTMLButtonElement>(null);
  const pickerButtonRef = useRef<HTMLButtonElement>(null);
  const cameraRef = cameraInputRef ?? localCameraRef;
  const inactive = busy || disabled;

  function handleInput(event: ChangeEvent<HTMLInputElement>, source: UploadSource) {
    const files = Array.from(event.target.files ?? []);
    event.target.value = '';
    if (files.length === 0) return;
    // Keep focus on the visible trigger rather than the hidden file input so modal
    // preview close/retake restores focus to the right button.
    const trigger = source === 'camera' ? cameraButtonRef.current : pickerButtonRef.current;
    trigger?.focus({ preventScroll: true });
    onFiles(files, source);
  }

  function openCamera() {
    if (inactive) return;
    cameraRef.current?.click();
  }

  function openPicker() {
    if (inactive) return;
    pickerRef.current?.click();
  }

  return (
    <div
      className={`image-upload-row camera-upload-row${className ? ` ${className}` : ''}`}
    >
      {cameraAvailable && (
        <>
          <input
            ref={cameraRef}
            id={cameraId}
            className="sr-only"
            type="file"
            accept="image/*"
            capture="environment"
            tabIndex={-1}
            aria-hidden="true"
            onChange={(event) => handleInput(event, 'camera')}
            disabled={inactive}
          />
          <button
            ref={cameraButtonRef}
            type="button"
            className={`btn-quiet file-picker-trigger${inactive ? ' is-disabled' : ''}`}
            aria-label={cameraAriaLabel}
            aria-describedby={hintId}
            aria-disabled={inactive}
            onClick={openCamera}
          >
            <IconCamera size={15} />
            Take photo
          </button>
        </>
      )}
      <input
        ref={pickerRef}
        id={pickerId}
        className="sr-only"
        type="file"
        accept={pickerAccept}
        multiple={multiple}
        tabIndex={-1}
        aria-hidden="true"
        onChange={(event) => handleInput(event, 'picker')}
        disabled={inactive}
      />
      <button
        ref={pickerButtonRef}
        type="button"
        className={`btn-quiet file-picker-trigger${inactive ? ' is-disabled' : ''}`}
        aria-label={pickerAriaLabel}
        aria-describedby={hintId}
        aria-disabled={inactive}
        onClick={openPicker}
      >
        {pickerIcon ?? <IconUpload size={15} />}
        {busy ? busyLabel : pickerLabel}
      </button>
      {hint && (
        <span className="hint image-upload-hint" id={hintId}>
          {hint}
        </span>
      )}
    </div>
  );
}
