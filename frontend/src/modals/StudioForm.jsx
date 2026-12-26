import { useState } from 'react';

import { api } from '../api';
import { useModal } from '../components/Modal';
import { useToast } from '../components/Toast';

/** New + edit studio. Pass `existing` to edit, omit it to create. */
export default function StudioForm({ existing, onSaved }) {
  const { close } = useModal();
  const toast = useToast();

  const [name, setName] = useState(existing?.name || '');
  const [serial, setSerial] = useState(existing?.lock_serial || '');
  const [notes, setNotes] = useState(existing?.notes || '');

  const save = async () => {
    if (!name.trim()) return toast('Give the room a name', 'bad');
    const body = { name: name.trim(), notes, lock_serial: serial.trim() || null };
    try {
      if (existing) {
        await api(`/studios/${existing.id}`, { method: 'PUT', body });
        toast('Saved');
      } else {
        await api('/studios', { method: 'POST', body });
        toast('Studio added');
      }
      close();
      onSaved();
    } catch (e) { toast(e.message, 'bad'); }
  };

  return (
    <>
      <h3>{existing ? 'Edit studio' : 'New studio'}</h3>
      <div className="mh">
        A class is taught in one room, and its sessions follow it there. Two
        rooms is what lets two classes run at the same hour.
      </div>
      <label>NAME</label>
      <input value={name} onChange={e => setName(e.target.value)} placeholder="Studio 1" />
      <label>DOOR LOCK SERIAL</label>
      <input value={serial} onChange={e => setSerial(e.target.value)}
             placeholder="BK5433491" style={{ fontFamily: 'var(--mono)' }} />
      {/* The fallback, said where somebody is deciding whether to type a
          serial at all. A room left blank opens whichever lock .env names,
          which is what keeps a one-lock academy working after it gains a
          second room — and is also how a third room could quietly open the
          first room's door, so it is stated rather than left to be found. */}
      <div className="mh">
        On the EZVIZ device page: Device Information &rarr; Serial Number.
        Left blank, this room opens the lock configured in <code>.env</code>.
      </div>
      <label>NOTES</label>
      <input value={notes} onChange={e => setNotes(e.target.value)}
             placeholder="Mirrored wall, barre on both sides" />
      <div className="acts">
        <button onClick={close}>Cancel</button>
        <button className="pri" onClick={save}>{existing ? 'Save' : 'Create'}</button>
      </div>
    </>
  );
}
