import { useEffect, useRef } from "react";
import * as THREE from "three";

/**
 * Pulsating particle ring (the HUD orb), pure Three.js.
 * Concentric rings of additive cyan particles that breathe, counter-rotate
 * and sway around a glowing MORPHEUS wordmark.
 */
export default function Hologram() {
  const mountRef = useRef(null);

  useEffect(() => {
    const mount = mountRef.current;
    if (!mount) return;

    const scene = new THREE.Scene();
    const camera = new THREE.PerspectiveCamera(48, 1, 0.1, 100);
    camera.position.set(0, 1.4, 4.6);
    camera.lookAt(0, 0, 0);

    const renderer = new THREE.WebGLRenderer({ antialias: true, alpha: true });
    renderer.setClearColor(0x000000, 0);
    renderer.setPixelRatio(Math.min(window.devicePixelRatio, 2));
    mount.appendChild(renderer.domElement);

    const group = new THREE.Group();
    scene.add(group);

    const buildRing = (radius, count, spread, bright) => {
      const pos = new Float32Array(count * 3);
      const col = new Float32Array(count * 3);
      for (let i = 0; i < count; i++) {
        const a = Math.random() * Math.PI * 2;
        const r = radius + (Math.random() - 0.5) * spread;
        pos[i * 3] = Math.cos(a) * r;
        pos[i * 3 + 1] = Math.sin(a) * r;
        pos[i * 3 + 2] = (Math.random() - 0.5) * 0.08;
        const t = Math.random();
        col[i * 3] = (0.15 + 0.6 * t) * bright;
        col[i * 3 + 1] = (0.75 + 0.25 * t) * bright;
        col[i * 3 + 2] = bright;
      }
      const geo = new THREE.BufferGeometry();
      geo.setAttribute("position", new THREE.BufferAttribute(pos, 3));
      geo.setAttribute("color", new THREE.BufferAttribute(col, 3));
      const mat = new THREE.PointsMaterial({
        size: 0.022,
        vertexColors: true,
        transparent: true,
        opacity: 0.85,
        blending: THREE.AdditiveBlending,
        depthWrite: false,
      });
      return new THREE.Points(geo, mat);
    };

    const rings = [
      buildRing(0.98, 600, 0.03, 1.0),
      buildRing(1.1, 850, 0.06, 0.95),
      buildRing(1.26, 750, 0.05, 0.9),
      buildRing(1.4, 650, 0.08, 0.85),
      buildRing(1.56, 500, 0.1, 0.7),
    ];
    rings.forEach((p, i) => {
      p.userData.speed = (i % 2 ? -1 : 1) * (0.08 + i * 0.04);
      group.add(p);
    });

    const dust = buildRing(1.9, 400, 0.7, 0.35);
    dust.material.size = 0.015;
    dust.userData.speed = -0.03;
    group.add(dust);

    const layers = [...rings, dust];
    group.rotation.x = -0.32;

    const resize = () => {
      const w = mount.clientWidth;
      const h = mount.clientHeight;
      if (!w || !h) return;
      camera.aspect = w / h;
      // Pull the camera back in narrow panes so the full ring stays visible:
      // half-width at the ring plane = tan(vFov/2) * dist * aspect.
      const need = 1.75 / (Math.tan((48 / 2) * (Math.PI / 180)) * camera.aspect);
      const dist = Math.max(4.81, need);
      camera.position.z = Math.sqrt(Math.max(dist * dist - 1.4 * 1.4, 4.6 * 4.6));
      camera.lookAt(0, 0, 0);
      camera.updateProjectionMatrix();
      renderer.setSize(w, h);
    };
    resize();
    window.addEventListener("resize", resize);

    let raf = 0;
    let prev = performance.now();
    const animate = (t) => {
      raf = requestAnimationFrame(animate);
      const dt = Math.min((t - prev) / 1000, 0.05);
      prev = t;
      const e = t / 1000;

      // pulsating breath: scale + glow
      group.scale.setScalar(1 + Math.sin(e * 1.4) * 0.045);
      const glow = 0.62 + 0.28 * (0.5 + 0.5 * Math.sin(e * 1.4));
      for (const p of layers) {
        p.material.opacity = p === dust ? glow * 0.5 : glow;
        p.rotation.z += p.userData.speed * dt;
      }
      group.rotation.z = Math.sin(e * 0.1) * 0.15;

      renderer.render(scene, camera);
    };
    raf = requestAnimationFrame(animate);

    return () => {
      cancelAnimationFrame(raf);
      window.removeEventListener("resize", resize);
      for (const p of layers) {
        p.geometry.dispose();
        p.material.dispose();
      }
      renderer.dispose();
      if (renderer.domElement.parentNode === mount) {
        mount.removeChild(renderer.domElement);
      }
    };
  }, []);

  return (
    <div className="absolute inset-0 overflow-hidden rounded-2xl bg-[radial-gradient(circle_at_center,rgba(0,229,255,0.07),transparent_60%)]">
      <div ref={mountRef} className="absolute inset-0" />
      <div className="pointer-events-none absolute inset-0 flex flex-col items-center justify-center">
        <h1 className="font-display text-[clamp(1rem,3vw,3.2rem)] tracking-[0.35em] glow">
          MORPHEUS
        </h1>
        <p className="mt-4 text-[9px] tracking-[0.35em] text-hud/60 uppercase xl:text-[10px] xl:tracking-[0.6em]">
          Neural Interface Active
        </p>
      </div>
    </div>
  );
}
