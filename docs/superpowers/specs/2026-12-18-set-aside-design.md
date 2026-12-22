# "JARVIS studies on his own": the new name, and Cancel that sets work aside — design (short)

Date: 2026-12-18. A small change to both apps: FCC 6.15.1 and JARVIS 3.12.2.

## Intent (the owner's words)

"Rename it to jarvis studies on his own and make a feature where after I pause the studying, next to resume there
should be a cancel button for things I don't want him to continue at that moment, but he keeps a backup after I cancel
it unless I tell him to delete it." Asked whether a cancelled item can be picked up again later or is stopped for
good, the owner chose **set it aside** (he can carry on with it later).

Why: the owner took "Autopilot" for the video-transcription part; it is JARVIS studying and working on his own, so
the name should say so. Sometimes he is on something the owner doesn't want right now, and stopping it must not lose
it.

## Goals

1. **Rename.** In the Orb, "Autopilot" becomes "JARVIS studies on his own": the bar at the top of the activity
   panel, the settings section, and the activity lines ("On his own: used …").
2. **Cancel next to Resume.** When he is paused in the middle of a study or one of the owner's projects, a Cancel
   button sits next to Resume. One click, no question: nothing is lost.
3. **Set aside.** Cancel sets the item aside: it stops, and its notes and progress (how far he got) are kept as they
   are. He never picks it up again by himself, a study topic leaves his study list, and Resume moves on to the next
   thing.
4. **The set-aside list.** Under the bar, each set-aside item has **Carry on** (he continues from where he stopped)
   and **Delete**. In the chat the owner can say "carry on with coyote time" or "delete the coyote time study".
5. **Delete only on the owner's word.** Delete removes only that item's own notes folder
   (`JARVIS_Brain/Projects/<kind>/<title>`) and its progress record, never other notes. On Windows the folder goes
   to the Recycle Bin, so a mistake can be undone. A study topic that is deleted leaves the Study Corner list.

## Non-goals

- Stopping a chat answer (that is the Orb's Stop button) or changing how Pause works.
- Setting aside finished or already-cancelled work.

## Anti-goals

- Cancel loses any of his work.
- Delete touches anything outside that item's folder.
- JARVIS deletes without the owner's word.
- JARVIS picks a set-aside item back up by himself.

## Approaches

1. **JARVIS keeps track of "set aside" (picked).** A new set-aside state inside JARVIS for studies and projects, with
   tools to set aside, carry on and delete. The Orb's buttons just call them. The Orb, the Orb's chat and LM Studio's
   chat all see the same list, and it survives restarts. Costs an update to both apps (they are always updated
   together).
2. **Only the Orb remembers it.** The Orb would skip set-aside items, but JARVIS would still see them as unfinished
   and could carry on with them in a chat. Rejected: two places that disagree.
3. **Reuse JARVIS's "cancel for good".** Least work, but "cancelled" means finished to JARVIS today, and carrying on
   later would bend that meaning. Rejected.

## Decided

- **Who may delete.** The Orb's Delete button asks "Delete <title> and the notes he made for it? It goes to the
  Recycle Bin." In a chat, JARVIS's delete works only while the Orb has passed on the owner's permission for risky
  actions (his own message says delete, or answers yes to JARVIS's question), the same rule as pressing Delete or
  Send on a website. Without it, and in LM Studio's chat, JARVIS asks the owner and points to the Orb's list.
- **Off Windows** (the test machines) Delete moves the folder into the workspace's `_backups/deleted` instead of a
  Recycle Bin, so it can still be undone.
- **Paused mid-step.** The studying already stops between steps when paused, so Cancel never cuts a step in half.

## Changed after the owner's live test (2026-12-22, FCC 6.15.3 and JARVIS 3.12.3)

He deleted a study and JARVIS still said it was running at step 3 of 9. Found by replaying it on the real FCC and
JARVIS: while he studies, JARVIS saves his older steps as notes in `JARVIS_Brain/Memory`, outside the item's folder,
and the briefing at the start of a chat listed them as things the owner had asked him to remember. So:

- **Delete also takes that item's step notes** ("Steps on his own <run id> ...") and their lines in the Memory Index,
  to the same Recycle Bin. This widens goal 5 and the second anti-goal: the button already says "and the notes he made
  for it", and these are notes he made for it. Nothing else outside the folder is touched.
- **Delete works on an item he is still on,** on the owner's word in the chat, without setting it aside first.
- JARVIS's step notes are no longer listed as memories, and its card leaves the Activity panel with it.

## Left to the builder

- Tool names and how the chat's words ("coyote time") find the item.
- How a set-aside item shows in the Orb's activity list.
- Version numbers and the changelog wording.
