JARVIS 3D website
=================
A gold particle orb (three.js) that changes shape as you scroll:
sphere (voice) -> network (memory) -> sound waves (video notes) -> page layout (websites) -> sphere.
Drag with the mouse to spin it, click empty space to send a pulse, and try the Ask demo at the bottom
(set answers only; the orb "talks" while it types).

Open it: browsers block 3D module files opened straight from disk, so serve the folder:
  cd JARVIS_3D_Site
  py -m http.server 8000
then open http://127.0.0.1:8000

Everything is in this folder (no internet needed):
  index.html, style.css, main.js   the page
  vendor/three.min.js              three.js r187 (MIT, see vendor/THREE_LICENSE.txt), trimmed to what the page uses
  vendor/gsap.min.js, ScrollTrigger.min.js   GSAP 3.15 (free "no charge" GSAP licence)

People who ask their system for less motion get a still orb that jumps between shapes, and no typing effect.
