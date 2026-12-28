import { useState } from 'react';

import { api } from '../api';
import { useModal } from '../components/Modal';
import { useToast } from '../components/Toast';

/** New + edit class. Pass `existing` to edit, omit it to create. */
export default function ClassForm({ existing, instructors = [], studios = [], onSaved }) {
  const { close } = useModal();
  const toast = useToast();

  const [name, setName] = useState(existing?.name || '');
  const [description, setDescription] = useState(existing?.description || '');
  const [duration, setDuration] = useState(existing?.duration_hours ?? 1.5);
  const [level, setLevel] = useState(existing?.level || '');
  const [colour, setColour] = useState(existing?.colour || '#141414');
  const [instructorId, setInstructorId] = useState(
    existing?.instructor_id != null ? String(existing.instructor_id) : '',
  );
  // The room. A new class takes the first one rather than "none": every
  // class is taught somewhere, and a class with no room would put its
  // sessions in no room — where slot_conflict() can see nothing to clash
  // with, which is the double booking the rule exists to prevent.
  const [studioId, setStudioId] = useState(
    existing?.studio_id != null ? String(existing.studio_id)
      : (studios[0] ? String(studios[0].id) : ''),
  );

  const save = async () => {
    if (!name.trim()) return toast('Name is required', 'bad');
    const body = {
      name, description, colour, duration_hours: Number(duration), level,
      instructor_id: instructorId === '' ? null : Number(instructorId),
      studio_id: studioId === '' ? null : Number(studioId),
    };
    try {
      if (existing) {
        const r = await api(`/classes/${existing.id}`, { method: 'PUT', body });
        // Two of the three defaults cascade onto the class's upcoming
        // sessions — the instructor and the room — and the length
        // deliberately does not (see api/classes.py). Each is reported
        // only when it actually moved something.
        const did = [];
        if (r.cascaded_sessions) {
          did.push(`${r.cascaded_sessions} now show this instructor`);
        }
        if (r.moved_sessions) {
          did.push(`${r.moved_sessions} moved to this room`);
        }
        // A room clash is named rather than failing the save, the same way
        // repeating a term names a taken evening: the other room may well
        // be busy at that hour, which is exactly what two rooms makes
        // possible, and the session stays where it already was.
        const clashes = r.studio_clashes || [];
        if (clashes.length) {
          toast(`Saved${did.length ? ` — ${did.join(', ')}` : ''}. `
            + `${clashes.length} stayed in the other room — ${clashes[0]}`
            + (clashes.length > 1 ? ` (and ${clashes.length - 1} more)` : ''), 'bad');
        } else {
          toast(did.length ? `Saved — ${did.join(', ')}` : 'Saved');
        }
      } else {
        await api('/classes', { method: 'POST', body });
        toast('Class created');
      }
      close();
      onSaved();
    } catch (e) { toast(e.message, 'bad'); }
  };

  return (
    <>
      <h3>{existing ? 'Edit class' : 'New class'}</h3>
      {existing
        ? <div className="mh">The instructor and the studio also apply to every
            upcoming session of this class. The length does not — each session
            keeps the one it was scheduled with, and that is what decides when it
            closes and its no-shows become absent.</div>
        : <div className="mh">Sessions are scheduled separately once the class exists.</div>}
      <label>NAME</label>
      <input value={name} onChange={e => setName(e.target.value)} placeholder="Ballet" />
      <label>DESCRIPTION</label>
      <textarea value={description} onChange={e => setDescription(e.target.value)} />
      <div className="fieldrow">
        <div>
          {/* The usual length, offered when somebody schedules a session of
              this class. It is not the length of any session already on the
              timetable: each of those carries its own, and changing this
              leaves every one of them exactly as it is. */}
          <label>USUAL LENGTH (HOURS)</label>
          <input type="number" step="0.25" min="0.25" value={duration}
                 onChange={e => setDuration(e.target.value)} />
          <div className="mh">Offered when you schedule a session. Sessions already on the timetable keep their own length.</div>
        </div>
        <div>
          <label>LEVEL</label>
          <input value={level} onChange={e => setLevel(e.target.value)} placeholder="All levels" />
        </div>
      </div>
      <label>INSTRUCTOR</label>
      <select value={instructorId} onChange={e => setInstructorId(e.target.value)}>
        <option value="">— none —</option>
        {instructors.map(i => (
          <option key={i.id} value={i.id}>{i.name}{i.specialty ? ` — ${i.specialty}` : ''}</option>
        ))}
      </select>
      <div className="hint">
        The default a new session for this class falls back to. Changing it also updates every
        upcoming session that hasn't happened yet — each one can still be changed individually.
      </div>
      <label>STUDIO</label>
      <select value={studioId} onChange={e => setStudioId(e.target.value)}>
        {!studios.length && <option value="">— no studios yet —</option>}
        {studios.map(st => <option key={st.id} value={st.id}>{st.name}</option>)}
      </select>
      <div className="hint">
        The room this class is taught in. Changing it moves every upcoming
        session there too — any that the other room is already busy for at
        that hour stay put, and the save says which.
      </div>
      <label>COLOUR</label>
      <input type="color" value={colour} onChange={e => setColour(e.target.value)} />
      <div className="acts">
        <button onClick={close}>Cancel</button>
        <button className="pri" onClick={save}>{existing ? 'Save' : 'Create'}</button>
      </div>
    </>
  );
}
