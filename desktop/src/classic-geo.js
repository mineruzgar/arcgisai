(function (global) {
  const canvas = document.getElementById("classicGeoCanvas");
  if (!canvas) return;

  const ctx = canvas.getContext("2d");
  let raf = null;
  let nodes = [];
  let pulses = [];
  let t = 0;
  const sweepOrigin = { x: 0.82, y: 0.22 };

  function isActive() {
    return (
      document.documentElement.dataset.uiTheme === "classic" &&
      !document.body.classList.contains("reduce-motion")
    );
  }

  function resize() {
    canvas.width = global.innerWidth;
    canvas.height = global.innerHeight;
    if (!nodes.length || nodes.length < 18) {
      nodes = Array.from({ length: 22 }, () => spawn());
    }
  }

  function spawn() {
    return {
      x: Math.random() * canvas.width,
      y: Math.random() * canvas.height,
      vx: (Math.random() - 0.5) * 0.18,
      vy: (Math.random() - 0.5) * 0.18,
      r: 1.2 + Math.random() * 2,
      pulse: Math.random() * Math.PI * 2,
    };
  }

  function brandColor(alpha) {
    const navy = getComputedStyle(document.documentElement).getPropertyValue("--brand-navy").trim() || "#163d6b";
    const hex = navy.replace("#", "");
    const r = parseInt(hex.slice(0, 2), 16);
    const g = parseInt(hex.slice(2, 4), 16);
    const b = parseInt(hex.slice(4, 6), 16);
    return `rgba(${r},${g},${b},${alpha})`;
  }

  function drawGrid() {
    const step = 56;
    const offsetX = (t * 0.35) % step;
    const offsetY = (t * 0.22) % step;
    ctx.strokeStyle = brandColor(0.07);
    ctx.lineWidth = 1;
    for (let x = -step; x < canvas.width + step; x += step) {
      ctx.beginPath();
      ctx.moveTo(x + offsetX, 0);
      ctx.lineTo(x + offsetX, canvas.height);
      ctx.stroke();
    }
    for (let y = -step; y < canvas.height + step; y += step) {
      ctx.beginPath();
      ctx.moveTo(0, y + offsetY);
      ctx.lineTo(canvas.width, y + offsetY);
      ctx.stroke();
    }
  }

  function maybeSpawnPulse() {
    if (t % 180 !== 0 || pulses.length > 4) return;
    pulses.push({
      x: canvas.width * (0.18 + Math.random() * 0.64),
      y: canvas.height * (0.2 + Math.random() * 0.55),
      r: 8,
      maxR: 90 + Math.random() * 70,
      alpha: 0.42,
    });
  }

  function drawAnalysisPulses() {
    pulses = pulses.filter((pulse) => {
      pulse.r += 1.1;
      pulse.alpha *= 0.985;
      if (pulse.r >= pulse.maxR || pulse.alpha < 0.03) return false;
      ctx.beginPath();
      ctx.arc(pulse.x, pulse.y, pulse.r, 0, Math.PI * 2);
      ctx.strokeStyle = brandColor(pulse.alpha);
      ctx.lineWidth = 1.4;
      ctx.setLineDash([5, 9]);
      ctx.stroke();
      ctx.setLineDash([]);
      return true;
    });
  }

  function drawRadarSweep() {
    const ox = canvas.width * sweepOrigin.x;
    const oy = canvas.height * sweepOrigin.y;
    const radius = Math.min(canvas.width, canvas.height) * 0.22;
    const angle = (t * 0.018) % (Math.PI * 2);

    ctx.save();
    ctx.translate(ox, oy);
    ctx.rotate(angle);
    const gradient = ctx.createLinearGradient(0, 0, radius, 0);
    gradient.addColorStop(0, brandColor(0));
    gradient.addColorStop(0.55, brandColor(0.14));
    gradient.addColorStop(1, brandColor(0.32));
    ctx.beginPath();
    ctx.moveTo(0, 0);
    ctx.arc(0, 0, radius, -0.35, 0.35);
    ctx.closePath();
    ctx.fillStyle = gradient;
    ctx.fill();
    ctx.beginPath();
    ctx.moveTo(0, 0);
    ctx.lineTo(radius, 0);
    ctx.strokeStyle = brandColor(0.35);
    ctx.lineWidth = 1.2;
    ctx.stroke();
    ctx.restore();

    ctx.beginPath();
    ctx.arc(ox, oy, radius * 0.55, 0, Math.PI * 2);
    ctx.strokeStyle = brandColor(0.1);
    ctx.lineWidth = 1;
    ctx.stroke();
  }

  function drawNodes() {
    const linkDist = 140;
    for (let i = 0; i < nodes.length; i += 1) {
      const a = nodes[i];
      a.x += a.vx;
      a.y += a.vy;
      a.pulse += 0.03;
      if (a.x < 0 || a.x > canvas.width) a.vx *= -1;
      if (a.y < 0 || a.y > canvas.height) a.vy *= -1;

      for (let j = i + 1; j < nodes.length; j += 1) {
        const b = nodes[j];
        const dx = a.x - b.x;
        const dy = a.y - b.y;
        const dist = Math.hypot(dx, dy);
        if (dist < linkDist) {
          const alpha = (1 - dist / linkDist) * 0.22;
          ctx.strokeStyle = brandColor(alpha);
          ctx.lineWidth = 0.8;
          ctx.beginPath();
          ctx.moveTo(a.x, a.y);
          ctx.lineTo(b.x, b.y);
          ctx.stroke();
        }
      }
    }

    nodes.forEach((p) => {
      const glow = 0.35 + Math.sin(p.pulse) * 0.2;
      ctx.beginPath();
      ctx.arc(p.x, p.y, p.r + 3, 0, Math.PI * 2);
      ctx.fillStyle = brandColor(glow * 0.12);
      ctx.fill();
      ctx.beginPath();
      ctx.arc(p.x, p.y, p.r, 0, Math.PI * 2);
      ctx.fillStyle = brandColor(0.55);
      ctx.fill();
    });
  }

  function tick() {
    if (!isActive()) {
      ctx.clearRect(0, 0, canvas.width, canvas.height);
      raf = null;
      return;
    }
    t += 1;
    ctx.clearRect(0, 0, canvas.width, canvas.height);
    drawGrid();
    drawRadarSweep();
    maybeSpawnPulse();
    drawAnalysisPulses();
    drawNodes();
    raf = requestAnimationFrame(tick);
  }

  function start() {
    if (!isActive() || raf) return;
    resize();
    raf = requestAnimationFrame(tick);
  }

  function stop() {
    if (raf) cancelAnimationFrame(raf);
    raf = null;
    ctx.clearRect(0, 0, canvas.width, canvas.height);
  }

  global.addEventListener("resize", () => {
    if (isActive()) resize();
  });

  global.ClassicGeo = { start, stop, isActive };
})(window);
