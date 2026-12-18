import test from 'node:test';
import assert from 'node:assert/strict';
import { RobotStateMachine, VALID_STATES } from '../src/stateMachine.js';
import { createRobotRig } from '../src/robotModel.js';
import { init as initRobot3D } from '../src/index.js';

function stepFor(sm, seconds, dt = 1 / 60) {
  const steps = Math.round(seconds / dt);
  let pose;
  for (let i = 0; i < steps; i += 1) {
    pose = sm.step(dt);
  }
  return pose;
}

test('all valid states produce finite pose transforms', () => {
  for (const state of VALID_STATES) {
    const sm = new RobotStateMachine();
    sm.setState(state);
    const pose = stepFor(sm, 0.5);
    assert.equal(pose.state, state);
    for (const [key, value] of Object.entries(pose)) {
      if (typeof value === 'number') {
        assert.ok(Number.isFinite(value), `${state}.${key} should be finite, got ${value}`);
      }
    }
  }
});

test('thinking and working states activate distinct expressive rigs', () => {
  const sm = new RobotStateMachine();
  sm.setState('thinking');
  const thinkPose = stepFor(sm, 0.4);
  assert.ok(thinkPose.thinkRingAlpha > 0.7, 'thinking ring should fade in');
  assert.ok(thinkPose.workHaloAlpha < 0.1, 'work halo should stay hidden');
  assert.ok(thinkPose.rightArmPitch < -0.5, 'right arm should raise toward chin in thinking');
  assert.ok(thinkPose.headRoll > 0.12, 'head should tilt in thinking');

  sm.setState('working');
  const workPoseA = stepFor(sm, 0.25);
  const workPoseB = stepFor(sm, 0.15);
  assert.ok(workPoseA.workHaloAlpha > 0.5, 'work halo should fade in');
  assert.ok(workPoseA.thinkRingAlpha < 0.3, 'thinking ring should fade out');
  assert.ok(
    Math.abs(workPoseA.leftArmPitch - workPoseB.leftArmPitch) > 0.02 ||
      Math.abs(workPoseA.rightArmPitch - workPoseB.rightArmPitch) > 0.02,
    'working arms should animate over time',
  );
});

test('talking state syncs mouth level and equalizer bars to RMS envelope', () => {
  const sm = new RobotStateMachine();
  sm.setState('talking');
  // Loud vowel envelope vs silence envelope
  sm.playEnvelope([0.95, 0.95, 0.95, 0.95, 0.95, 0.95], 25);
  const loudPose = stepFor(sm, 0.12);

  sm.playEnvelope([0.0, 0.0, 0.0, 0.0, 0.0, 0.0], 25);
  const quietPose = stepFor(sm, 0.16);

  assert.ok(loudPose.mouthLevel > quietPose.mouthLevel + 0.3, 'loud envelope should raise mouthLevel');
  assert.ok(loudPose.mouthBars[2] > quietPose.mouthBars[2] + 0.2, 'center bar should track amplitude');
});

test('drag velocity creates clamped inertia tilt and release triggers drop bounce', () => {
  const sm = new RobotStateMachine();
  sm.setDragging(true, 99999, -99999);
  const dragPose = stepFor(sm, 0.25);
  assert.ok(Math.abs(dragPose.bodyRoll) <= 0.36, 'bodyRoll must remain safely clamped');
  assert.ok(Math.abs(dragPose.legDangleZ) <= 0.5, 'legDangleZ must remain safely clamped');
  assert.equal(sm.getDesiredFps(), 60);

  sm.setDragging(false);
  const bouncePose = sm.step(1 / 60);
  assert.ok(sm.bounceVelY < -1.0, 'release must impart drop bounce impulse');
  assert.ok(Number.isFinite(bouncePose.scaleY));
  // After settling, spring returns close to neutral
  const settled = stepFor(sm, 1.5);
  assert.ok(Math.abs(settled.legDangleZ) < 0.02);
  assert.ok(Math.abs(settled.bodyRoll) < 0.02);
});

test('idle auto-sleep engages after threshold and wakes cleanly on interaction', () => {
  const sm = new RobotStateMachine({ sleepAfterSec: 5 });
  const awakePose = stepFor(sm, 1);
  assert.equal(awakePose.sleeping, false);
  assert.equal(sm.getDesiredFps(), 24);

  const sleepPose = stepFor(sm, 5);
  assert.equal(sleepPose.sleeping, true);
  assert.ok(sleepPose.eyeOpen < 0.3, 'sleeping eyes should close to narrow slits');
  assert.equal(sm.getDesiredFps(), 12);

  sm.setHovered(true);
  const wokePose = stepFor(sm, 0.3);
  assert.equal(wokePose.sleeping, false);
  assert.ok(wokePose.eyeOpen > 0.7, 'eyes should reopen on hover');
});

test('cursor look-at clamps extreme inputs safely', () => {
  const sm = new RobotStateMachine();
  sm.setCursor(100, -100, true);
  const pose = stepFor(sm, 0.5);
  assert.ok(pose.eyeOffsetX <= 0.05 && pose.eyeOffsetX >= 0.03);
  assert.ok(pose.eyeOffsetY <= 0.04 && pose.eyeOffsetY >= 0.02);
  assert.ok(Math.abs(pose.headYaw) <= 0.35);
});

test('createRobotRig constructs, applies all valid states, updates theme, and disposes cleanly', () => {
  const prevDoc = globalThis.document;
  globalThis.document = {
    createElement() {
      return {
        width: 128,
        height: 128,
        getContext() {
          return null;
        },
      };
    },
  };
  try {
    const rig = createRobotRig('#00f0ff');
    const sm = new RobotStateMachine();
    for (const st of VALID_STATES) {
      sm.setState(st);
      const pose = stepFor(sm, 0.25);
      rig.applyPose(pose);
    }
    rig.setAccentColor('#3b82f6');
    rig.dispose();
  } finally {
    globalThis.document = prevDoc;
  }
});

test('init disposes any stale __jiniRobotInstance bound to the same canvas before re-initializing', () => {
  let disposedCount = 0;
  const fakeCanvas = {
    __jiniRobotInstance: {
      dispose() {
        disposedCount += 1;
      },
    },
    addEventListener() {},
    removeEventListener() {},
  };
  let fallbackCalled = false;
  const res = initRobot3D(fakeCanvas, {
    onFallback() {
      fallbackCalled = true;
    },
  });
  assert.equal(res, null);
  assert.equal(fallbackCalled, true);
  assert.equal(disposedCount, 1);
});
