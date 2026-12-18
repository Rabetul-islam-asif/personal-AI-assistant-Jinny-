import {
  ACESFilmicToneMapping,
  CanvasTexture,
  DirectionalLight,
  HemisphereLight,
  LinearFilter,
  Mesh,
  MeshBasicMaterial,
  PerspectiveCamera,
  PlaneGeometry,
  PMREMGenerator,
  PointLight,
  Scene,
  SRGBColorSpace,
  WebGLRenderer,
} from 'three';
import { RoomEnvironment } from 'three/addons/environments/RoomEnvironment.js';
import { createRobotRig } from './robotModel.js';
import { RobotStateMachine } from './stateMachine.js';

export { RobotStateMachine, VALID_STATES } from './stateMachine.js';

function createSpeechCapsuleHUD(initialAccent = '#2f80ff') {
  const canvas = document.createElement('canvas');
  canvas.width = 440;
  canvas.height = 96;
  const ctx = canvas.getContext('2d');

  const tex = new CanvasTexture(canvas);
  tex.colorSpace = SRGBColorSpace;
  tex.minFilter = LinearFilter;
  tex.magFilter = LinearFilter;

  const geo = new PlaneGeometry(2.15, 0.47);
  const mat = new MeshBasicMaterial({
    map: tex,
    transparent: true,
    depthWrite: false,
    depthTest: false,
  });
  const mesh = new Mesh(geo, mat);
  mesh.position.set(0, -0.34, 0.55);
  mesh.renderOrder = 20;
  mesh.visible = false;

  let currentText = '';
  let accentHex = initialAccent || '#2f80ff';

  function drawRoundedRect(c, x, y, w, h, r) {
    c.beginPath();
    c.moveTo(x + r, y);
    c.lineTo(x + w - r, y);
    c.quadraticCurveTo(x + w, y, x + w, y + r);
    c.lineTo(x + w, y + h - r);
    c.quadraticCurveTo(x + w, y + h, x + w - r, y + h);
    c.lineTo(x + r, y + h);
    c.quadraticCurveTo(x, y + h, x, y + h - r);
    c.lineTo(x, y + r);
    c.quadraticCurveTo(x, y, x + r, y);
    c.closePath();
  }

  function redraw() {
    if (!ctx) return;
    const text = (currentText || '').trim();
    if (!text) {
      mesh.visible = false;
      ctx.clearRect(0, 0, canvas.width, canvas.height);
      tex.needsUpdate = true;
      return;
    }

    mesh.visible = true;
    ctx.clearRect(0, 0, canvas.width, canvas.height);

    // Measure text width dynamically so pill hugs short & longer Bengali lines crisply
    ctx.font = '600 22px "Nirmala UI", "Noto Sans Bengali", "Hind Siliguri", "Segoe UI", sans-serif';
    const clipped = text.length > 42 ? `${text.slice(0, 39)}...` : text;
    const measured = ctx.measureText(clipped).width;
    const padX = 28;
    const pillW = Math.max(150, Math.min(canvas.width - 16, measured + padX * 2));
    const pillH = 54;
    const pillX = (canvas.width - pillW) * 0.5;
    const pillY = 24;

    // Tiny pointer triangle aiming up at the robot's boots
    ctx.save();
    ctx.fillStyle = 'rgba(12, 16, 36, 0.90)';
    ctx.beginPath();
    ctx.moveTo(canvas.width * 0.5 - 8, pillY + 2);
    ctx.lineTo(canvas.width * 0.5 + 8, pillY + 2);
    ctx.lineTo(canvas.width * 0.5, pillY - 9);
    ctx.closePath();
    ctx.fill();

    // Pill glass fill & luminous border
    drawRoundedRect(ctx, pillX, pillY, pillW, pillH, 22);
    ctx.fillStyle = 'rgba(12, 16, 36, 0.90)';
    ctx.fill();

    ctx.lineWidth = 2.5;
    ctx.strokeStyle = accentHex;
    ctx.stroke();

    ctx.fillStyle = '#eef4ff';
    ctx.textAlign = 'center';
    ctx.textBaseline = 'middle';
    ctx.fillText(clipped, canvas.width * 0.5, pillY + pillH * 0.5 + 1, pillW - 32);
    ctx.restore();

    tex.needsUpdate = true;
  }

  return {
    mesh,
    setText(text) {
      const clean = String(text || '').trim();
      if (clean === currentText) return;
      currentText = clean;
      redraw();
    },
    setAccent(hex) {
      const next = hex && hex !== '#00f0ff' ? hex : '#3b82f6';
      if (next !== accentHex) {
        accentHex = next;
        if (currentText) redraw();
      }
    },
    dispose() {
      geo.dispose();
      mat.dispose();
      tex.dispose();
    },
  };
}

/**
 * Initialize the 3D Cyber Jini Robot inside a transparent <canvas>.
 * Supports both DOM overlay mode and hidden WebGL -> Win32 UpdateLayeredWindow streaming.
 */
export function init(canvas, options = {}) {
  if (!canvas) {
    throw new Error('Robot3D.init requires a <canvas> element');
  }
  if (canvas.__jiniRobotInstance && typeof canvas.__jiniRobotInstance.dispose === 'function') {
    try {
      canvas.__jiniRobotInstance.dispose();
    } catch {
      // ignore cleanup errors on stale instance
    }
  }

  let renderer;
  try {
    renderer = new WebGLRenderer({
      canvas,
      alpha: true,
      antialias: true,
      premultipliedAlpha: true,
      powerPreference: 'high-performance',
    });
  } catch (err) {
    if (typeof options.onFallback === 'function') {
      options.onFallback(err);
    }
    return null;
  }

  renderer.setClearColor(0x000000, 0);
  renderer.outputColorSpace = SRGBColorSpace;
  renderer.toneMapping = ACESFilmicToneMapping;
  renderer.toneMappingExposure = 1.05;

  const scene = new Scene();
  scene.background = null;

  // Soft studio reflections via bundled RoomEnvironment (zero external assets/CDN)
  let pmrem = null;
  let envRT = null;
  try {
    pmrem = new PMREMGenerator(renderer);
    const roomEnv = new RoomEnvironment();
    envRT = pmrem.fromScene(roomEnv, 0.04);
    scene.environment = envRT.texture;
    roomEnv.dispose();
  } catch {
    envRT = null;
  }

  const camera = new PerspectiveCamera(35, 220 / 260, 0.1, 100);
  camera.position.set(0, 1.02, 5.15);
  camera.lookAt(0, 0.88, 0);

  // Studio lights from user's Three.js robot design
  scene.add(new HemisphereLight(0xdfe3ff, 0x2a1d55, 0.6));

  const keyLight = new DirectionalLight(0xffffff, 1.6);
  keyLight.position.set(2.5, 4, 5);
  scene.add(keyLight);

  const rimBlue = new PointLight(0x3a8bff, 10, 10);
  rimBlue.position.set(3, 1.5, -2);
  scene.add(rimBlue);

  const rimPurple = new PointLight(0xa066ff, 10, 10);
  rimPurple.position.set(-3, 1.5, -2);
  scene.add(rimPurple);

  const stateMachine = new RobotStateMachine({
    blinking: options.blinking !== undefined ? options.blinking : true,
    hover: options.hover !== undefined ? options.hover : true,
    sleepAfterSec: options.sleepAfterSec !== undefined ? options.sleepAfterSec : 60,
  });

  const rig = createRobotRig(options.accentColor || '#00f0ff');
  scene.add(rig.root);

  const speechHUD = createSpeechCapsuleHUD('#3b82f6');
  scene.add(speechHUD.mesh);

  let width = 220;
  let height = 260;
  let fixedSize = null;
  let streamConfig = null;
  let streamGen = 0;
  let pixelBuf = null;
  let inFlight = false;

  function resize() {
    if (fixedSize && fixedSize.w > 0 && fixedSize.h > 0) {
      width = fixedSize.w;
      height = fixedSize.h;
      renderer.setPixelRatio(1);
      renderer.setSize(width, height, false);
      camera.aspect = width / height;
      camera.updateProjectionMatrix();
      return;
    }
    const rect = canvas.getBoundingClientRect();
    const w = Math.max(40, Math.round(rect.width || canvas.clientWidth || 220));
    const h = Math.max(40, Math.round(rect.height || canvas.clientHeight || 260));
    width = w;
    height = h;
    const dpr = Math.min(window.devicePixelRatio || 1, 2);
    renderer.setPixelRatio(dpr);
    renderer.setSize(w, h, false);
    camera.aspect = w / h;
    camera.updateProjectionMatrix();
  }

  resize();

  // Optional legacy silhouette mask extractor (disabled automatically during ULW_ALPHA stream)
  const GW = 45;
  const GH = 55;
  const maskCanvas = document.createElement('canvas');
  maskCanvas.width = GW;
  maskCanvas.height = GH;
  const maskCtx = maskCanvas.getContext('2d', { willReadFrequently: true });
  let lastMaskKey = '';
  let lastMaskAt = 0;
  let forceMaskNext = true;

  function computeSilhouetteRects(capsuleRect) {
    if (streamConfig || !maskCtx || typeof options.onMaskUpdate !== 'function') return;

    maskCtx.clearRect(0, 0, GW, GH);
    maskCtx.drawImage(canvas, 0, 0, GW, GH);
    const data = maskCtx.getImageData(0, 0, GW, GH).data;

    const grid = new Uint8Array(GW * GH);
    for (let y = 0; y < GH; y += 1) {
      for (let x = 0; x < GW; x += 1) {
        if (data[(y * GW + x) * 4 + 3] > 12) {
          for (let dy = -1; dy <= 1; dy += 1) {
            const ny = y + dy;
            if (ny < 0 || ny >= GH) continue;
            for (let dx = -1; dx <= 1; dx += 1) {
              const nx = x + dx;
              if (nx >= 0 && nx < GW) {
                grid[ny * GW + nx] = 1;
              }
            }
          }
        }
      }
    }

    if (capsuleRect && capsuleRect.width > 0 && capsuleRect.height > 0 && width > 0 && height > 0) {
      const cx0 = Math.max(0, Math.floor((capsuleRect.left / width) * GW) - 1);
      const cy0 = Math.max(0, Math.floor((capsuleRect.top / height) * GH) - 1);
      const cx1 = Math.min(GW, Math.ceil((capsuleRect.right / width) * GW) + 1);
      const cy1 = Math.min(GH, Math.ceil((capsuleRect.bottom / height) * GH) + 1);
      for (let y = cy0; y < cy1; y += 1) {
        for (let x = cx0; x < cx1; x += 1) {
          grid[y * GW + x] = 1;
        }
      }
    }

    const rects = [];
    for (let y = 0; y < GH; y += 1) {
      let x = 0;
      while (x < GW) {
        while (x < GW && grid[y * GW + x] === 0) x += 1;
        if (x >= GW) break;
        const xStart = x;
        while (x < GW && grid[y * GW + x] === 1) x += 1;
        rects.push([xStart, y, x, y + 1]);
      }
    }

    if (rects.length === 0) {
      rects.push([8, 6, GW - 8, GH - 6]);
    }

    const key = rects.map((r) => `${r[0]},${r[1]},${r[2]},${r[3]}`).join(';');
    if (key !== lastMaskKey) {
      lastMaskKey = key;
      options.onMaskUpdate(rects, GW, GH);
    }
  }

  let disposed = false;
  let active = true;
  let rafId = 0;
  let streamTimerId = 0;
  let lastFrameTime = performance.now();
  let lastRenderTime = 0;
  let capsuleElement = options.capsuleElement || null;

  const onContextLost = (ev) => {
    ev.preventDefault();
    if (typeof options.onFallback === 'function') {
      options.onFallback(new Error('WebGL context lost'));
    }
  };
  canvas.addEventListener('webglcontextlost', onContextLost);

  const onVisibilityChange = () => {
    lastFrameTime = performance.now();
  };
  document.addEventListener('visibilitychange', onVisibilityChange);

  let resizeObserver = null;
  if (typeof ResizeObserver !== 'undefined') {
    resizeObserver = new ResizeObserver(() => {
      if (!fixedSize) {
        resize();
        forceMaskNext = true;
      }
    });
    resizeObserver.observe(canvas);
  }

  function stepRender(now) {
    const rawDesired = stateMachine.getDesiredFps();
    const desiredFps = streamConfig
      ? Math.min(rawDesired, stateMachine.dragging ? 48 : rawDesired > 24 ? 36 : rawDesired)
      : rawDesired;
    const minIntervalMs = 1000 / Math.max(8, desiredFps);

    if (!streamConfig && now - lastRenderTime < minIntervalMs * 0.88) {
      return;
    }

    const dt = Math.min(0.1, Math.max(0.001, (now - lastFrameTime) / 1000));
    lastFrameTime = now;
    lastRenderTime = now;

    const pose = stateMachine.step(dt);
    rig.applyPose(pose);
    renderer.render(scene, camera);

    if (streamConfig && pixelBuf && !inFlight) {
      try {
        const gl = renderer.getContext();
        gl.readPixels(
          0,
          0,
          streamConfig.width,
          streamConfig.height,
          gl.RGBA,
          gl.UNSIGNED_BYTE,
          pixelBuf,
        );
        inFlight = true;
        const postGen = streamGen;
        fetch(streamConfig.url, {
          method: 'POST',
          headers: {
            'X-Jini-Token': streamConfig.token,
            'X-Frame-W': String(streamConfig.width),
            'X-Frame-H': String(streamConfig.height),
            'X-Bottom-Up': '1',
            'X-Premultiplied': '1',
          },
          body: pixelBuf,
        })
          .catch(() => {})
          .finally(() => {
            if (streamGen === postGen) {
              inFlight = false;
            }
          });
      } catch {
        inFlight = false;
      }
      return;
    }

    const maskInterval = stateMachine.dragging ? 55 : pose.sleeping ? 900 : 110;
    if (forceMaskNext || now - lastMaskAt >= maskInterval) {
      lastMaskAt = now;
      forceMaskNext = false;
      let capRect = null;
      if (capsuleElement && capsuleElement.classList.contains('visible')) {
        const cr = capsuleElement.getBoundingClientRect();
        const canvasRect = canvas.getBoundingClientRect();
        capRect = {
          left: cr.left - canvasRect.left,
          top: cr.top - canvasRect.top,
          right: cr.right - canvasRect.left,
          bottom: cr.bottom - canvasRect.top,
          width: cr.width,
          height: cr.height,
        };
      }
      computeSilhouetteRects(capRect);
    }
  }

  function rafLoop(now) {
    if (disposed || streamConfig) {
      rafId = 0;
      return;
    }
    rafId = requestAnimationFrame(rafLoop);
    if (!active || document.hidden) {
      lastFrameTime = now;
      return;
    }
    stepRender(now);
  }

  function scheduleStreamTick() {
    if (disposed || !streamConfig) {
      streamTimerId = 0;
      return;
    }
    if (active) {
      stepRender(performance.now());
    }
    const rawDesired = stateMachine.getDesiredFps();
    const targetFps = Math.min(rawDesired, stateMachine.dragging ? 48 : rawDesired > 24 ? 36 : rawDesired);
    const delayMs = Math.max(12, Math.round(1000 / Math.max(8, targetFps)));
    streamTimerId = setTimeout(scheduleStreamTick, delayMs);
  }

  rafId = requestAnimationFrame(rafLoop);

  const api = {
    setState(state) {
      const s = stateMachine.setState(state);
      forceMaskNext = true;
      return s;
    },
    setSpeechText(text) {
      speechHUD.setText(text);
    },
    playEnvelope(levels, fps = 25) {
      stateMachine.playEnvelope(levels, fps);
    },
    setHovered(isHovered) {
      stateMachine.setHovered(isHovered);
    },
    setCursor(nx, ny, isCursorActive = true) {
      stateMachine.setCursor(nx, ny, isCursorActive);
    },
    setDragging(isDragging, vx = 0, vy = 0) {
      stateMachine.setDragging(isDragging, vx, vy);
      forceMaskNext = true;
    },
    setActive(isActive) {
      active = Boolean(isActive);
      if (active) {
        lastFrameTime = performance.now();
        forceMaskNext = true;
      }
    },
    startFrameStream(url, token, pw, ph) {
      const targetW = Math.max(64, Math.min(1024, Math.round(Number(pw) || 220)));
      const targetH = Math.max(64, Math.min(1024, Math.round(Number(ph) || 260)));
      const nextUrl = String(url || '');
      const nextToken = String(token || '');
      if (
        streamConfig &&
        streamConfig.url === nextUrl &&
        streamConfig.token === nextToken &&
        streamConfig.width === targetW &&
        streamConfig.height === targetH &&
        pixelBuf
      ) {
        active = true;
        if (rafId) {
          cancelAnimationFrame(rafId);
          rafId = 0;
        }
        if (!streamTimerId && !disposed) {
          lastFrameTime = performance.now();
          scheduleStreamTick();
        }
        return;
      }
      streamGen += 1;
      streamConfig = { url: nextUrl, token: nextToken, width: targetW, height: targetH };
      fixedSize = { w: targetW, h: targetH };
      pixelBuf = new Uint8Array(targetW * targetH * 4);
      inFlight = false;
      active = true;
      resize();
      if (rafId) {
        cancelAnimationFrame(rafId);
        rafId = 0;
      }
      if (streamTimerId) {
        clearTimeout(streamTimerId);
        streamTimerId = 0;
      }
      lastFrameTime = performance.now();
      scheduleStreamTick();
    },
    stopFrameStream() {
      streamGen += 1;
      streamConfig = null;
      fixedSize = null;
      pixelBuf = null;
      inFlight = false;
      if (streamTimerId) {
        clearTimeout(streamTimerId);
        streamTimerId = 0;
      }
      resize();
      if (!disposed && !rafId) {
        lastFrameTime = performance.now();
        rafId = requestAnimationFrame(rafLoop);
      }
    },
    setCapsuleElement(el) {
      capsuleElement = el;
      forceMaskNext = true;
    },
    notifyCapsuleChanged() {
      forceMaskNext = true;
    },
    setTheme(theme = {}) {
      if (theme.accentColor) {
        rig.setAccentColor(theme.accentColor);
        speechHUD.setAccent(theme.accentColor);
      }
      stateMachine.setOptions({
        blinking: theme.blinking,
        hover: theme.hover,
      });
    },
    resize() {
      resize();
      forceMaskNext = true;
    },
    dispose() {
      if (disposed) return;
      disposed = true;
      streamGen += 1;
      streamConfig = null;
      if (canvas.__jiniRobotInstance === api) {
        canvas.__jiniRobotInstance = null;
      }
      if (rafId) cancelAnimationFrame(rafId);
      if (streamTimerId) clearTimeout(streamTimerId);
      if (resizeObserver) resizeObserver.disconnect();
      document.removeEventListener('visibilitychange', onVisibilityChange);
      canvas.removeEventListener('webglcontextlost', onContextLost);
      speechHUD.dispose();
      rig.dispose();
      if (envRT) envRT.dispose();
      if (pmrem) pmrem.dispose();
      renderer.dispose();
    },
  };
  canvas.__jiniRobotInstance = api;
  return api;
}
