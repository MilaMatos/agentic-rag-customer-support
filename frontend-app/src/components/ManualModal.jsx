import { useEffect, useState } from 'react';
import { api } from '../services/api';

function renderInlineBold(text) {
  const parts = text.split(/(\*\*.*?\*\*)/g);
  return parts.map((part, i) =>
    part.startsWith('**') && part.endsWith('**') ? (
      <strong key={i} className="font-semibold text-light-on-surface">
        {part.slice(2, -2)}
      </strong>
    ) : (
      part
    )
  );
}

function SimpleMarkdown({ content = '' }) {
  const lines = content.split('\n');
  return (
    <div className="flex flex-col gap-sm font-body text-body-sm text-light-on-surface leading-relaxed">
      {lines.map((rawLine, idx) => {
        const line = rawLine.trim();
        if (!line) return <div key={idx} className="h-1" />;
        if (line.startsWith('### ')) {
          return (
            <h3 key={idx} className="mt-sm font-headline text-headline-sm text-light-primary">
              {line.slice(4)}
            </h3>
          );
        }
        if (line.startsWith('## ')) {
          return (
            <h2 key={idx} className="mt-md font-headline text-headline-md text-light-on-surface">
              {line.slice(3)}
            </h2>
          );
        }
        if (line.startsWith('# ')) {
          return (
            <h1 key={idx} className="font-headline text-headline-lg text-light-on-surface">
              {line.slice(2)}
            </h1>
          );
        }
        if (line.startsWith('- ') || line.startsWith('* ')) {
          return (
            <div key={idx} className="flex items-start gap-sm pl-sm">
              <span className="text-light-primary mt-0.5">•</span>
              <p className="flex-1">{renderInlineBold(line.slice(2))}</p>
            </div>
          );
        }
        return <p key={idx}>{renderInlineBold(line)}</p>;
      })}
    </div>
  );
}

export default function ManualModal({ chunkId, onClose }) {
  const [data, setData] = useState(null);
  const [tab, setTab] = useState('section');
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState('');

  useEffect(() => {
    if (!chunkId) return;
    let active = true;
    setLoading(true);
    setError('');

    api
      .getManual(chunkId)
      .then((res) => {
        if (!active) return;
        setData(res);
        setTab(res.section_content ? 'section' : 'full');
      })
      .catch((err) => {
        if (!active) return;
        setError(err.message || 'Erro ao carregar o manual.');
      })
      .finally(() => {
        if (active) setLoading(false);
      });

    return () => {
      active = false;
    };
  }, [chunkId]);

  useEffect(() => {
    const onKeyDown = (e) => {
      if (e.key === 'Escape') onClose();
    };
    window.addEventListener('keydown', onKeyDown);
    return () => window.removeEventListener('keydown', onKeyDown);
  }, [onClose]);

  if (!chunkId) return null;

  return (
    <div
      className="fixed inset-0 z-50 bg-black/50 flex items-center justify-center p-lg"
      onClick={onClose}
    >
      <div
        className="w-full max-w-3xl max-h-[85vh] rounded-lg bg-light-surface border border-light-outline-variant shadow-lg flex flex-col overflow-hidden"
        onClick={(e) => e.stopPropagation()}
      >
        <header className="px-xl py-md border-b border-light-outline-variant flex items-center justify-between gap-md bg-light-surface-container-low">
          <div className="flex items-center gap-sm min-w-0">
            <span className="material-symbols-outlined text-light-primary">menu_book</span>
            <div className="min-w-0">
              <div className="flex items-center gap-sm flex-wrap">
                <h2 className="font-headline text-headline-md text-light-on-surface truncate">
                  {data?.section_title || data?.category || 'Manual Operacional'}
                </h2>
                <span className="px-sm py-xs rounded-sm bg-light-tertiary-container text-light-on-tertiary-container font-mono text-mono-sm">
                  {chunkId}
                </span>
              </div>
              {data && (
                <p className="font-body text-body-sm text-light-on-surface-variant">
                  Categoria: {data.category} · Documento: {data.doc_id}
                </p>
              )}
            </div>
          </div>

          <button
            type="button"
            onClick={onClose}
            className="p-xs rounded hover:bg-light-surface-container text-light-on-surface-variant"
            title="Fechar (Esc)"
          >
            <span className="material-symbols-outlined">close</span>
          </button>
        </header>

        {data?.section_content && (
          <div className="px-xl pt-sm border-b border-light-outline-variant flex items-center gap-lg bg-light-surface">
            <button
              type="button"
              onClick={() => setTab('section')}
              className={`pb-sm border-b-2 font-label text-label-md transition-colors ${
                tab === 'section'
                  ? 'border-light-primary text-light-primary'
                  : 'border-transparent text-light-on-surface-variant'
              }`}
            >
              Seção Citada (SEC-{String(data.section_number).padStart(2, '0')})
            </button>
            <button
              type="button"
              onClick={() => setTab('full')}
              className={`pb-sm border-b-2 font-label text-label-md transition-colors ${
                tab === 'full'
                  ? 'border-light-primary text-light-primary'
                  : 'border-transparent text-light-on-surface-variant'
              }`}
            >
              Manual Completo
            </button>
          </div>
        )}

        <div className="flex-1 overflow-y-auto px-xl py-lg">
          {loading ? (
            <p className="font-body text-body-sm text-light-on-surface-variant">
              Carregando manual...
            </p>
          ) : error ? (
            <p className="font-body text-body-sm text-light-error">{error}</p>
          ) : (
            <SimpleMarkdown
              content={tab === 'section' && data?.section_content ? data.section_content : data?.full_content}
            />
          )}
        </div>
      </div>
    </div>
  );
}