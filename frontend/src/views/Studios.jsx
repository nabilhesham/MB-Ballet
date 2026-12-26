import { useNavigate } from 'react-router-dom';

import { api, useApi } from '../api';
import { useModal } from '../components/Modal';
import { useConfirm } from '../components/ConfirmModal';
import { useToast } from '../components/Toast';
import { Pill } from '../components/Pill';
import Empty from '../components/Empty';
import StudioForm from '../modals/StudioForm';

/**
 * Which lock a room opens, as a pill.
 *
 * Three answers and they are not interchangeable. A serial of its own is
 * the ordinary case; the `.env` fallback is what keeps a one-lock academy
 * working the day it gains a second room, and is worth saying out loud
 * because two rooms both falling back open the *same* door; and no lock at
 * all is a room reception has to walk to, which the kiosk shows by offering
 * no button for it.
 */
export function LockPill({ lock }) {
  if (lock === 'studio') return <Pill kind="ok">own lock</Pill>;
  if (lock === 'env') return <Pill kind="warn">lock from .env</Pill>;
  return <Pill kind="grey">no lock</Pill>;
}

export default function Studios() {
  const { data: list, loading, error, reload } = useApi('/studios');
  const { open } = useModal();
  const confirm = useConfirm();
  const toast = useToast();
  const nav = useNavigate();

  if (loading) return <Empty>Loading…</Empty>;
  if (error) return <Empty>Could not load: {error.message}</Empty>;

  const archive = s => confirm({
    title: `Archive ${s.name}?`,
    message: s.classes || s.upcoming
      ? `${s.classes} class(es) and ${s.upcoming} upcoming session(s) still name `
        + 'this room. They stay exactly where they are and the room keeps holding '
        + 'their slots — it just stops being offered when you schedule something new.'
      : 'It stops being offered when you schedule something new. Nothing else changes.',
    label: 'Archive',
    onConfirm: async () => {
      await api(`/studios/${s.id}`, { method: 'DELETE' });
      toast('Studio archived');
      reload();
    },
  });

  return (
    <>
      <div className="head">
        <div>
          <h1>Studios</h1>
          <div className="sub">
            {list.length} room{list.length === 1 ? '' : 's'} — a class is taught in one,
            and two rooms is what lets two classes run at the same hour
          </div>
        </div>
        <div className="row">
          <button onClick={() => nav('/studios/archived')}>Archived</button>
          <button className="pri" onClick={() => open(<StudioForm onSaved={reload} />)}>
            New studio
          </button>
        </div>
      </div>

      {list.length ? (
        <div className="grid g3">
          {list.map(s => (
            <div key={s.id} className="box">
              <div className="row" style={{ justifyContent: 'space-between' }}>
                <div style={{ fontWeight: 600, fontSize: 17 }}>{s.name}</div>
                <LockPill lock={s.lock} />
              </div>
              {s.notes && <div className="sub" style={{ marginTop: 6 }}>{s.notes}</div>}
              <div className="row" style={{ marginTop: 14 }}>
                <Pill kind="info">{s.classes} class{s.classes === 1 ? '' : 'es'}</Pill>
                <Pill kind="grey">{s.upcoming} upcoming</Pill>
              </div>
              {s.lock_serial && (
                <div className="sub num" style={{ marginTop: 10 }}>{s.lock_serial}</div>
              )}
              <div className="row" style={{ marginTop: 14 }}>
                <button className="sm"
                        onClick={() => open(<StudioForm existing={s} onSaved={reload} />)}>
                  Edit
                </button>
                <button className="sm danger" onClick={() => archive(s)}>Archive</button>
              </div>
            </div>
          ))}
        </div>
      ) : (
        <div className="box">
          <Empty title="No studios yet">Add a room before scheduling anything in it.</Empty>
        </div>
      )}
    </>
  );
}
