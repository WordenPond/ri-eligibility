import { useEffect, useId, useState } from 'react';
import { useTranslation } from 'react-i18next';

import { Button } from './Button';

/**
 * A button for what can't be undone (ending, taking back, deciding): the first press only asks,
 * and nothing is sent until "Yes" is pressed. Focus moves to the question's "Yes", and "No" puts
 * the button back.
 */
export function ConfirmButton({
  children,
  onConfirm,
  busy = false,
  primary = false,
}: {
  children: string;
  onConfirm: () => void | Promise<void>;
  busy?: boolean;
  primary?: boolean;
}) {
  const { t } = useTranslation();
  const yes = useId();
  const [asking, setAsking] = useState(false);
  useEffect(() => {
    if (asking) document.getElementById(yes)?.focus();
  }, [asking, yes]);
  if (!asking)
    return (
      <Button primary={primary} busy={busy} onClick={() => setAsking(true)}>
        {children}
      </Button>
    );
  return (
    <div role="group" aria-label={children} className="inline-flex flex-wrap items-center gap-2">
      <span>{t('confirm.question')}</span>
      <Button
        id={yes}
        primary
        busy={busy}
        onClick={() => {
          void Promise.resolve(onConfirm()).finally(() => setAsking(false));
        }}
      >
        {t('confirm.yes', { action: children })}
      </Button>
      <Button onClick={() => setAsking(false)}>{t('confirm.no')}</Button>
    </div>
  );
}
