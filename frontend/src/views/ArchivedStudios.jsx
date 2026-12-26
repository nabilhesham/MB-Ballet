import { api, useApi } from '../api';
import { useToast } from '../components/Toast';
import DataTable from '../components/DataTable';
import Empty from '../components/Empty';
import { LockPill } from './Studios';

/** Archived studios, with a way back — see Studios.jsx's "Archived" button. */
export default function ArchivedStudios() {
  const { data: list, loading, error, reload } = useApi('/studios?status=archived');
  const toast = useToast();

  if (loading) return <Empty>Loading…</Empty>;
  if (error) return <Empty>Could not load: {error.message}</Empty>;

  const unarchive = async s => {
    await api(`/studios/${s.id}/unarchive`, { method: 'POST' });
    toast('Studio restored');
    reload();
  };

  return (
    <>
      <div className="head">
        <div>
          <h1>Archived studios</h1>
          <div className="sub">
            {list.length} archived — anything already scheduled in one is still
            there, and the room still holds its slots
          </div>
        </div>
      </div>

      <div className="box pad0 dt-host">
        <DataTable
          rows={list} rowKey={r => r.id} empty="Nothing archived."
          columns={[
            { label: 'NAME', sortValue: r => r.name, cell: r => r.name },
            {
              label: 'LOCK', sortValue: r => r.lock, sortable: false,
              cell: r => <LockPill lock={r.lock} />,
            },
            {
              label: 'SERIAL', className: 'mute num', hideSm: true,
              sortValue: r => r.lock_serial || '', cell: r => r.lock_serial || '—',
            },
            {
              label: 'CLASSES', className: 'num mute',
              sortValue: r => r.classes, cell: r => r.classes,
            },
            {
              label: 'UPCOMING', className: 'num mute',
              sortValue: r => r.upcoming, cell: r => r.upcoming,
            },
            {
              label: '', sortable: false, className: 'right',
              cell: r => <button className="sm" onClick={() => unarchive(r)}>Unarchive</button>,
            },
          ]}
        />
      </div>
    </>
  );
}
