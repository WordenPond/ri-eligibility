import { useEffect, useId, useRef, type ReactNode } from 'react';
import { useTranslation } from 'react-i18next';
import { useNavigationType } from 'react-router-dom';

/**
 * A page and its heading, which also names the browser tab (WCAG 2.4.2). Following a link moves
 * focus to the heading, because without a page load nothing else says that the page changed.
 */
export function Page({ title, children }: { title: string; children: ReactNode }) {
  const { t } = useTranslation();
  const id = useId();
  const heading = useRef<HTMLHeadingElement>(null);
  const followed = useNavigationType() === 'PUSH';
  const tab = `${title} | ${t('app.name')}`;

  useEffect(() => {
    document.title = tab;
  }, [tab]);
  useEffect(() => {
    if (followed) heading.current?.focus();
  }, [followed]);

  return (
    <section aria-labelledby={id}>
      <h1 ref={heading} id={id} tabIndex={-1} className="mb-4 text-2xl font-semibold">
        {title}
      </h1>
      {children}
    </section>
  );
}
