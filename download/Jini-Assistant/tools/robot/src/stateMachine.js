/**
 * Pure state machine and spring physics for the 3D Jini Robot Mascot.
 * Zero DOM / WebGL dependencies so it can be unit-tested cleanly in Node.
 */

export const VALID_STATES = [
  'idle',
  'summon',
  'listening',
  'thinking',
  'working',
  'talking',
  'dismiss',
];

function clamp(v, lo, hi) {
  return v < lo ? lo : v > hi ? hi : v;
}

function lerp(a, b, t) {
  return a + (b - a) * clamp(t, 0, 1);
}

function smoothExp(current, target, rate, dt) {
  if (dt <= 0) return current;
  return current + (target - current) * (1 - Math.exp(-rate * dt));
}

export class RobotStateMachine {
  constructor(options = {}) {
    this.options = {
      blinking: options.blinking !== undefined ? Boolean(options.blinking) : true,
      hover: options.hover !== undefined ? Boolean(options.hover) : true,
      sleepAfterSec: options.sleepAfterSec !== undefined ? Number(options.sleepAfterSec) : 60,
    };

    this.state = 'idle';
    this.prevState = 'idle';
    this.time = 0;
    this.stateTime = 0;
    this.idleSeconds = 0;

    // Cursor look-at normalized [-1, 1]
    this.cursorX = 0;
    this.cursorY = 0;
    this.cursorActive = false;
    this.hovered = false;

    // Drag & drop spring state
    this.dragging = false;
    this.dragVelX = 0;
    this.dragVelY = 0;
    this.dangleX = 0;
    this.dangleVelX = 0;
    this.dangleZ = 0;
    this.dangleVelZ = 0;
    this.bounceY = 0;
    this.bounceVelY = 0;
    this.squash = 0;
    this.squashVel = 0;

    // Blink state
    this._nextBlinkAt = 2.8;
    this._blinkProgress = -1;

    // Audio RMS envelope
    this._envelope = null;

    // Computed pose outputs
    this.pose = {
      state: 'idle',
      sleeping: false,
      sleepBlend: 0,
      hoverY: 0,
      bodyPitch: 0,
      bodyRoll: 0,
      bodyYaw: 0,
      scaleX: 1,
      scaleY: 1,
      scaleZ: 1,
      headPitch: 0,
      headYaw: 0,
      headRoll: 0,
      leftArmPitch: 0,
      leftArmRoll: 0.14,
      rightArmPitch: 0,
      rightArmRoll: -0.14,
      legDangleX: 0,
      legDangleZ: 0,
      eyeOpen: 1,
      eyeScale: 1,
      eyeOffsetX: 0,
      eyeOffsetY: 0,
      eyeGlow: 1,
      mouthLevel: 0,
      mouthBars: [0.08, 0.08, 0.08, 0.08, 0.08],
      corePulse: 0.45,
      earPulse: 0.4,
      thrusterGlow: 0.5,
      thinkRingAlpha: 0,
      thinkRingAngle: 0,
      workHaloAlpha: 0,
      workHaloAngle: 0,
    };
  }

  setOptions(opts = {}) {
    if (opts.blinking !== undefined) this.options.blinking = Boolean(opts.blinking);
    if (opts.hover !== undefined) this.options.hover = Boolean(opts.hover);
    if (opts.sleepAfterSec !== undefined) this.options.sleepAfterSec = Number(opts.sleepAfterSec);
  }

  setState(nextState) {
    const normalized = VALID_STATES.includes(nextState) ? nextState : 'idle';
    if (normalized !== this.state) {
      this.prevState = this.state;
      this.state = normalized;
      this.stateTime = 0;
    } else if (normalized === 'summon') {
      this.stateTime = 0;
    }
    if (normalized !== 'idle') {
      this.idleSeconds = 0;
    }
    if (normalized !== 'talking') {
      this._envelope = null;
    }
    if (normalized === 'summon') {
      this.bounceVelY = Math.max(this.bounceVelY, 1.4);
      this.squashVel = -1.6;
    }
    return this.state;
  }

  setHovered(isHovered) {
    this.hovered = Boolean(isHovered);
    if (this.hovered) {
      this.idleSeconds = 0;
    }
  }

  setCursor(nx, ny, active = true) {
    this.cursorX = clamp(Number(nx) || 0, -1, 1);
    this.cursorY = clamp(Number(ny) || 0, -1, 1);
    this.cursorActive = Boolean(active);
  }

  setDragging(active, vx = 0, vy = 0) {
    const isNow = Boolean(active);
    if (isNow && !this.dragging) {
      this.dragging = true;
      this.idleSeconds = 0;
      this.squashVel = 0.8;
    } else if (!isNow && this.dragging) {
      this.dragging = false;
      this.idleSeconds = 0;
      // Drop bounce impulse when released
      this.bounceVelY = -2.2;
      this.squashVel = -3.4;
      this.dragVelX = 0;
      this.dragVelY = 0;
    }
    if (isNow) {
      // Smooth velocity spikes from OS screen coordinate jitter
      const cvx = clamp(Number(vx) || 0, -2500, 2500);
      const cvy = clamp(Number(vy) || 0, -2500, 2500);
      this.dragVelX = lerp(this.dragVelX, cvx, 0.45);
      this.dragVelY = lerp(this.dragVelY, cvy, 0.45);
    }
  }

  playEnvelope(levels, fps = 25) {
    if (!Array.isArray(levels) || levels.length === 0) {
      this._envelope = null;
      return;
    }
    const clean = levels.map((v) => clamp(Number(v) || 0, 0, 1));
    this._envelope = {
      levels: clean,
      fps: clamp(Number(fps) || 25, 5, 120),
      startTime: this.time,
    };
  }

  _sampleMouthLevel() {
    if (this.state !== 'talking') {
      return 0;
    }
    if (this._envelope && this._envelope.levels.length > 0) {
      const elapsed = Math.max(0, this.time - this._envelope.startTime);
      const pos = elapsed * this._envelope.fps;
      const idx = Math.floor(pos);
      const levels = this._envelope.levels;
      if (idx < levels.length) {
        const next = idx + 1 < levels.length ? levels[idx + 1] : levels[idx] * 0.5;
        return clamp(lerp(levels[idx], next, pos - idx), 0.05, 1);
      }
      // Subtle residual decay after envelope finishes if still in talking state
      const tailElapsed = (pos - levels.length) / this._envelope.fps;
      if (tailElapsed < 0.25) {
        return clamp(0.15 * (1 - tailElapsed / 0.25), 0, 1);
      }
    }
    // Organic fallback speech cadence when TTS hasn't supplied an RMS envelope
    const syllable =
      0.5 +
      0.32 * Math.sin(this.time * 16.5) +
      0.18 * Math.sin(this.time * 27.3 + 0.9);
    return clamp(syllable, 0.12, 0.95);
  }

  _updateBlink(dt, sleeping) {
    if (sleeping) {
      this._blinkProgress = -1;
      return 0.14; // Narrow sleepy slit
    }
    if (!this.options.blinking) {
      return 1;
    }
    if (this._blinkProgress >= 0) {
      this._blinkProgress += dt / 0.15;
      if (this._blinkProgress >= 1) {
        this._blinkProgress = -1;
        this._nextBlinkAt = this.time + (2.9 + ((Math.sin(this.time * 13.7) + 1) * 0.8));
        return 1;
      }
      // Triangle close->open pulse
      const tri = 1 - Math.abs(this._blinkProgress * 2 - 1);
      return clamp(1 - tri * 0.95, 0.05, 1);
    }
    if (this.time >= this._nextBlinkAt) {
      this._blinkProgress = 0;
      return 0.9;
    }
    return 1;
  }

  step(rawDt = 1 / 60) {
    const dt = clamp(Number(rawDt) || 0, 0, 0.1);
    this.time += dt;
    this.stateTime += dt;

    if (this.state === 'idle' && !this.dragging && !this.hovered) {
      this.idleSeconds += dt;
    } else {
      this.idleSeconds = 0;
    }

    const sleeping =
      this.state === 'idle' &&
      !this.dragging &&
      !this.hovered &&
      this.idleSeconds >= this.options.sleepAfterSec;

    // 1. Damped springs for drag dangle, drop bounce, and squash/stretch
    const targetDangleZ = this.dragging ? clamp(-this.dragVelX * 0.00055, -0.42, 0.42) : 0;
    const targetDangleX = this.dragging ? clamp(this.dragVelY * 0.00045, -0.34, 0.34) : 0;
    const springK = 140;
    const springD = 18;

    this.dangleVelZ += ((targetDangleZ - this.dangleZ) * springK - this.dangleVelZ * springD) * dt;
    this.dangleZ = clamp(this.dangleZ + this.dangleVelZ * dt, -0.48, 0.48);

    this.dangleVelX += ((targetDangleX - this.dangleX) * springK - this.dangleVelX * springD) * dt;
    this.dangleX = clamp(this.dangleX + this.dangleVelX * dt, -0.4, 0.4);

    this.bounceVelY += ((0 - this.bounceY) * 180 - this.bounceVelY * 14) * dt;
    this.bounceY += this.bounceVelY * dt;

    this.squashVel += ((0 - this.squash) * 210 - this.squashVel * 15) * dt;
    this.squash += this.squashVel * dt;

    if (!this.dragging) {
      this.dragVelX = smoothExp(this.dragVelX, 0, 10, dt);
      this.dragVelY = smoothExp(this.dragVelY, 0, 10, dt);
    }

    // 2. State targets
    const p = this.pose;
    p.state = this.state;
    p.sleeping = sleeping;
    p.sleepBlend = smoothExp(p.sleepBlend, sleeping ? 1 : 0, 2.5, dt);

    let tHoverY = this.options.hover ? Math.sin(this.time * 2.2) * 0.055 : 0;
    let tBodyPitch = 0;
    let tBodyRoll = 0;
    let tBodyYaw = 0;
    let tHeadPitch = 0;
    let tHeadYaw = 0;
    let tHeadRoll = 0;
    let tLArmPitch = Math.sin(this.time * 1.9) * 0.06;
    let tLArmRoll = 0.14;
    let tRArmPitch = -Math.sin(this.time * 1.9) * 0.06;
    let tRArmRoll = -0.14;
    let tEyeScale = 1;
    let tEyeGlow = 1;
    let tCorePulse = 0.45 + 0.15 * Math.sin(this.time * 2.5);
    let tEarPulse = 0.4 + 0.12 * Math.cos(this.time * 2.5);
    let tThrusterGlow = 0.55 + 0.15 * Math.sin(this.time * 4.5);
    let tThinkAlpha = 0;
    let tWorkAlpha = 0;
    let tTargetScale = 1;

    switch (this.state) {
      case 'idle': {
        if (sleeping) {
          tHoverY = Math.sin(this.time * 1.0) * 0.02 - 0.05;
          tHeadPitch = 0.22 + Math.sin(this.time * 1.1) * 0.04;
          tHeadRoll = 0.08;
          tLArmPitch = 0.08;
          tRArmPitch = 0.08;
          tEyeGlow = 0.28 + 0.08 * Math.sin(this.time * 1.4);
          tCorePulse = 0.22 + 0.08 * Math.sin(this.time * 1.2);
          tThrusterGlow = 0.18;
        }
        break;
      }

      case 'summon': {
        const wave = Math.sin(this.stateTime * 11) * 0.35;
        tHoverY = Math.sin(this.time * 3.8) * 0.075 + 0.04;
        tBodyYaw = Math.sin(Math.min(this.stateTime, 0.8) * Math.PI * 2.5) * 0.25;
        tHeadPitch = -0.1;
        tRArmPitch = -1.15;
        tRArmRoll = -0.45 + wave;
        tLArmPitch = -0.35;
        tLArmRoll = 0.28;
        tEyeScale = 1.18;
        tEyeGlow = 1.45;
        tCorePulse = 0.95;
        tEarPulse = 0.9;
        tThrusterGlow = 1.15;
        break;
      }

      case 'listening': {
        tHoverY = Math.sin(this.time * 2.6) * 0.05 + 0.02;
        tBodyPitch = 0.08;
        tHeadPitch = -0.08;
        tHeadRoll = 0.11;
        tLArmPitch = -0.18;
        tLArmRoll = 0.2;
        tRArmPitch = -0.18;
        tRArmRoll = -0.2;
        tEyeScale = 1.16;
        tEyeGlow = 1.35;
        tCorePulse = 0.72 + 0.22 * Math.sin(this.time * 6.0);
        tEarPulse = 0.88 + 0.18 * Math.sin(this.time * 7.5);
        tThrusterGlow = 0.75;
        break;
      }

      case 'thinking': {
        tHoverY = Math.sin(this.time * 1.8) * 0.045;
        tHeadPitch = -0.06;
        tHeadRoll = 0.24;
        tHeadYaw = Math.sin(this.time * 1.5) * 0.14;
        // Raise right hand near chin/visor in thinking pose
        tRArmPitch = -0.92;
        tRArmRoll = 0.24;
        tLArmPitch = 0.12;
        tLArmRoll = 0.22;
        tEyeScale = 0.92;
        tEyeGlow = 1.2 + 0.2 * Math.sin(this.time * 5.0);
        tCorePulse = 0.65 + 0.25 * Math.sin(this.time * 4.5);
        tEarPulse = 0.75;
        tThinkAlpha = 1;
        p.thinkRingAngle = (p.thinkRingAngle + dt * 2.1) % (Math.PI * 2);
        break;
      }

      case 'working': {
        tHoverY = Math.sin(this.time * 4.2) * 0.035;
        tBodyPitch = 0.16;
        tHeadPitch = 0.14;
        tHeadYaw = Math.sin(this.time * 3.5) * 0.12;
        // Rapid alternating typing/crafting arm motion
        tLArmPitch = -0.78 + Math.sin(this.time * 13.0) * 0.28;
        tLArmRoll = 0.16;
        tRArmPitch = -0.78 - Math.sin(this.time * 13.0) * 0.28;
        tRArmRoll = -0.16;
        tEyeScale = 1.05;
        tEyeGlow = 1.4;
        tCorePulse = 0.85 + 0.15 * Math.sin(this.time * 10.0);
        tEarPulse = 0.85;
        tThrusterGlow = 0.95;
        tWorkAlpha = 1;
        p.workHaloAngle = (p.workHaloAngle + dt * 3.4) % (Math.PI * 2);
        break;
      }

      case 'talking': {
        const speech = this._sampleMouthLevel();
        p.mouthLevel = smoothExp(p.mouthLevel, speech, 26, dt);
        tHoverY = (this.options.hover ? Math.sin(this.time * 2.9) * 0.055 : 0) + p.mouthLevel * 0.025;
        tHeadPitch = -0.04 + Math.sin(this.time * 6.5) * 0.06 * (0.4 + p.mouthLevel);
        tHeadRoll = Math.sin(this.time * 3.1) * 0.07;
        // Expressive hand gestures synced lightly to speech amplitude
        tLArmPitch = -0.35 - p.mouthLevel * 0.38 + Math.sin(this.time * 5.2) * 0.16;
        tLArmRoll = 0.26 + p.mouthLevel * 0.15;
        tRArmPitch = -0.32 - p.mouthLevel * 0.32 + Math.cos(this.time * 4.8) * 0.16;
        tRArmRoll = -0.26 - p.mouthLevel * 0.15;
        tEyeScale = 1.06 + p.mouthLevel * 0.1;
        tEyeGlow = 1.15 + p.mouthLevel * 0.45;
        tCorePulse = 0.55 + p.mouthLevel * 0.65;
        tEarPulse = 0.6 + p.mouthLevel * 0.45;
        tThrusterGlow = 0.72 + p.mouthLevel * 0.35;
        break;
      }

      case 'dismiss': {
        tHoverY = -0.14;
        tTargetScale = 0.78;
        tHeadPitch = 0.26;
        tRArmPitch = -0.95;
        tRArmRoll = -0.42 + Math.sin(this.time * 8.0) * 0.28;
        tEyeGlow = 0.45;
        tCorePulse = 0.25;
        tThrusterGlow = 0.2;
        break;
      }
    }

    if (this.state !== 'talking') {
      p.mouthLevel = smoothExp(p.mouthLevel, 0, 18, dt);
    }

    // Equalizer mouth bars (5 bars reacting cleanly to mouthLevel)
    for (let i = 0; i < 5; i++) {
      const centerWeight = 1 - Math.abs(i - 2) * 0.18;
      const flutter = this.state === 'talking'
        ? 0.8 + 0.2 * Math.sin(this.time * (14 + i * 3.1) + i * 1.1)
        : 0;
      const targetBar = this.state === 'talking'
        ? clamp(0.14 + p.mouthLevel * centerWeight * flutter * 0.86, 0.1, 1)
        : 0.08;
      p.mouthBars[i] = smoothExp(p.mouthBars[i], targetBar, 24, dt);
    }

    // Cursor look-at bias (active when cursor tracked and not sleeping)
    let lookX = 0;
    let lookY = 0;
    if (this.cursorActive && !sleeping && this.state !== 'thinking') {
      lookX = this.cursorX;
      lookY = this.cursorY;
      tHeadYaw += lookX * 0.28;
      tHeadPitch += lookY * 0.18;
    } else if (this.state === 'thinking') {
      lookX = Math.sin(this.time * 2.1) * 0.55;
      lookY = -0.35;
    }

    // Drag inertia overrides body pitch/roll smoothly
    if (this.dragging) {
      tBodyRoll += clamp(-this.dragVelX * 0.00038, -0.35, 0.35);
      tBodyPitch += clamp(this.dragVelY * 0.00028, -0.25, 0.25);
      tHeadRoll += clamp(this.dragVelX * 0.00022, -0.2, 0.2);
      tThrusterGlow = Math.max(tThrusterGlow, 1.05);
    }

    // Smooth pose interpolation
    p.hoverY = smoothExp(p.hoverY, tHoverY, 9, dt) + this.bounceY * 0.12;
    p.bodyPitch = smoothExp(p.bodyPitch, tBodyPitch, 10, dt);
    p.bodyRoll = smoothExp(p.bodyRoll, tBodyRoll, 10, dt);
    p.bodyYaw = smoothExp(p.bodyYaw, tBodyYaw, 10, dt);

    const sy = clamp(tTargetScale + this.squash * 0.08, 0.65, 1.25);
    const sxz = clamp(tTargetScale - this.squash * 0.04, 0.65, 1.25);
    p.scaleY = smoothExp(p.scaleY, sy, 18, dt);
    p.scaleX = smoothExp(p.scaleX, sxz, 18, dt);
    p.scaleZ = smoothExp(p.scaleZ, sxz, 18, dt);

    p.headPitch = smoothExp(p.headPitch, tHeadPitch, 11, dt);
    p.headYaw = smoothExp(p.headYaw, tHeadYaw, 11, dt);
    p.headRoll = smoothExp(p.headRoll, tHeadRoll, 11, dt);

    p.leftArmPitch = smoothExp(p.leftArmPitch, tLArmPitch, 13, dt);
    p.leftArmRoll = smoothExp(p.leftArmRoll, tLArmRoll, 13, dt);
    p.rightArmPitch = smoothExp(p.rightArmPitch, tRArmPitch, 13, dt);
    p.rightArmRoll = smoothExp(p.rightArmRoll, tRArmRoll, 13, dt);

    p.legDangleX = this.dangleX;
    p.legDangleZ = this.dangleZ;

    p.eyeOpen = smoothExp(p.eyeOpen, this._updateBlink(dt, sleeping), 28, dt);
    p.eyeScale = smoothExp(p.eyeScale, tEyeScale, 12, dt);
    p.eyeOffsetX = smoothExp(p.eyeOffsetX, lookX * 0.045, 14, dt);
    p.eyeOffsetY = smoothExp(p.eyeOffsetY, -lookY * 0.032, 14, dt);
    p.eyeGlow = smoothExp(p.eyeGlow, tEyeGlow, 10, dt);

    p.corePulse = smoothExp(p.corePulse, tCorePulse, 12, dt);
    p.earPulse = smoothExp(p.earPulse, tEarPulse, 12, dt);
    p.thrusterGlow = smoothExp(p.thrusterGlow, tThrusterGlow, 12, dt);
    p.thinkRingAlpha = smoothExp(p.thinkRingAlpha, tThinkAlpha, 10, dt);
    p.workHaloAlpha = smoothExp(p.workHaloAlpha, tWorkAlpha, 10, dt);

    return {
      ...p,
      mouthBars: p.mouthBars.slice(),
    };
  }

  getDesiredFps() {
    if (
      this.dragging ||
      Math.abs(this.bounceY) > 0.005 ||
      Math.abs(this.dangleZ) > 0.005 ||
      this.state !== 'idle' ||
      this.hovered
    ) {
      return 60;
    }
    if (this.pose.sleeping) {
      return 12;
    }
    return 24;
  }
}
