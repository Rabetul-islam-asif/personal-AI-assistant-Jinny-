import {
  AddEquation,
  BoxGeometry,
  CanvasTexture,
  CapsuleGeometry,
  CircleGeometry,
  Color,
  CustomBlending,
  CylinderGeometry,
  Group,
  Mesh,
  MeshBasicMaterial,
  MeshStandardMaterial,
  OneFactor,
  OneMinusSrcAlphaFactor,
  PlaneGeometry,
  PointLight,
  SphereGeometry,
  Sprite,
  SpriteMaterial,
  SrcAlphaFactor,
  TorusGeometry,
} from 'three';

/**
 * Rounded-rectangle "squircle" sphere deformation matching the user's sleek dark visor design.
 */
function squircleSphere(exponent = 0.62) {
  const geo = new SphereGeometry(1, 48, 36);
  const pos = geo.attributes.position;
  const f = (v) => Math.sign(v) * Math.pow(Math.abs(v), exponent);
  for (let i = 0; i < pos.count; i += 1) {
    pos.setXYZ(i, f(pos.getX(i)), f(pos.getY(i)), f(pos.getZ(i)));
  }
  geo.computeVertexNormals();
  return geo;
}

function createGlowTexture(rgb) {
  const canvas = document.createElement('canvas');
  canvas.width = 128;
  canvas.height = 128;
  const ctx = canvas.getContext('2d');
  if (ctx) {
    const grad = ctx.createRadialGradient(64, 64, 0, 64, 64, 64);
    grad.addColorStop(0, `rgba(${rgb}, 0.72)`);
    grad.addColorStop(0.42, `rgba(${rgb}, 0.24)`);
    grad.addColorStop(1, `rgba(${rgb}, 0.0)`);
    ctx.fillStyle = grad;
    ctx.fillRect(0, 0, 128, 128);
  }
  const tex = new CanvasTexture(canvas);
  tex.needsUpdate = true;
  return tex;
}

function createShadowTexture() {
  const canvas = document.createElement('canvas');
  canvas.width = 128;
  canvas.height = 128;
  const ctx = canvas.getContext('2d');
  if (ctx) {
    const grad = ctx.createRadialGradient(64, 64, 4, 64, 64, 60);
    grad.addColorStop(0, 'rgba(10, 14, 34, 0.38)');
    grad.addColorStop(0.55, 'rgba(10, 14, 34, 0.14)');
    grad.addColorStop(1, 'rgba(10, 14, 34, 0.0)');
    ctx.fillStyle = grad;
    ctx.fillRect(0, 0, 128, 128);
  }
  const tex = new CanvasTexture(canvas);
  tex.needsUpdate = true;
  return tex;
}

/**
 * Builds the procedural glossy 3D Cyber Jini Robot rig based on the user's Three.js Bot design,
 * with transparent ULW_ALPHA-safe glow blending and full RobotStateMachine pose hooks.
 */
export function createRobotRig(initialAccent = '#00f0ff') {
  const geometries = [];
  const materials = [];
  const textures = [];

  const trackGeo = (g) => {
    geometries.push(g);
    return g;
  };
  const trackMat = (m) => {
    materials.push(m);
    return m;
  };
  const trackTex = (t) => {
    textures.push(t);
    return t;
  };

  function makeMesh(geo, mat, parent, pos = [0, 0, 0], scale = [1, 1, 1]) {
    const m = new Mesh(trackGeo(geo), mat);
    m.position.set(pos[0], pos[1], pos[2]);
    m.scale.set(scale[0], scale[1], scale[2]);
    parent.add(m);
    return m;
  }

  // Respect user's electric-blue signature highlight unless user customized another color
  const signatureBlue = new Color(0x2f80ff);
  const signatureEye = new Color(0xb06cff);
  const accentTarget = new Color(signatureBlue);
  const eyeTarget = new Color(signatureEye);

  function applyThemeHex(hex) {
    try {
      const normalized = String(hex || '').trim().toLowerCase();
      if (!normalized || normalized === '#00f0ff') {
        accentTarget.copy(signatureBlue);
        eyeTarget.copy(signatureEye);
      } else {
        accentTarget.set(hex);
        eyeTarget.set(hex).lerp(signatureEye, 0.35);
      }
    } catch {
      accentTarget.copy(signatureBlue);
      eyeTarget.copy(signatureEye);
    }
  }
  applyThemeHex(initialAccent);

  // Studio ceramic / glossy suit materials from the user's Three.js robot
  const matHelmet = trackMat(
    new MeshStandardMaterial({
      color: 0xeceaff,
      roughness: 0.28,
      metalness: 0.05,
      envMapIntensity: 0.72,
    }),
  );
  const matWhite = trackMat(
    new MeshStandardMaterial({
      color: 0xe4e0ff,
      roughness: 0.35,
      metalness: 0.05,
      envMapIntensity: 0.62,
    }),
  );
  const matVisor = trackMat(
    new MeshStandardMaterial({
      color: 0x090a1c,
      roughness: 0.08,
      metalness: 0.85,
      envMapIntensity: 0.48,
    }),
  );
  const matSuit = trackMat(
    new MeshStandardMaterial({
      color: 0x3b30a6,
      roughness: 0.45,
      metalness: 0.15,
      envMapIntensity: 0.5,
    }),
  );
  const matNavy = trackMat(
    new MeshStandardMaterial({
      color: 0x221c68,
      roughness: 0.5,
      metalness: 0.2,
      envMapIntensity: 0.4,
    }),
  );
  const matPurple = trackMat(
    new MeshStandardMaterial({
      color: 0x6a55e0,
      roughness: 0.4,
      metalness: 0.1,
      envMapIntensity: 0.5,
    }),
  );
  const matBlue = trackMat(
    new MeshStandardMaterial({
      color: accentTarget.clone(),
      emissive: accentTarget.clone(),
      emissiveIntensity: 1.3,
      roughness: 0.3,
    }),
  );
  const matEye = trackMat(
    new MeshBasicMaterial({
      color: eyeTarget.clone(),
    }),
  );
  const matEyeCore = trackMat(
    new MeshBasicMaterial({
      color: 0xe9d2ff,
    }),
  );
  const matMouthBar = trackMat(
    new MeshBasicMaterial({
      color: accentTarget.clone(),
      transparent: true,
      opacity: 0.32,
    }),
  );
  const matThinkOrb = trackMat(
    new MeshBasicMaterial({
      color: eyeTarget.clone(),
      transparent: true,
      opacity: 0.0,
    }),
  );
  const matHalo = trackMat(
    new MeshBasicMaterial({
      color: accentTarget.clone(),
      transparent: true,
      opacity: 0.0,
    }),
  );

  // Root & animation hierarchy
  const root = new Group();

  // Subtle floating ground shadow below boots (pure soft alpha radial texture)
  const shadowTex = trackTex(createShadowTexture());
  const shadowMat = trackMat(
    new MeshBasicMaterial({
      map: shadowTex,
      transparent: true,
      opacity: 0.48,
      depthWrite: false,
    }),
  );
  const shadowMesh = new Mesh(trackGeo(new PlaneGeometry(1.18, 0.48)), shadowMat);
  shadowMesh.rotation.x = -Math.PI * 0.46;
  shadowMesh.position.set(0, -0.05, 0);
  root.add(shadowMesh);

  const hoverGroup = new Group();
  root.add(hoverGroup);

  const bodyGroup = new Group();
  hoverGroup.add(bodyGroup);

  // ===== HEAD (y = 1.45) =====
  const headGroup = new Group();
  headGroup.position.set(0, 1.45, 0);
  bodyGroup.add(headGroup);

  // Big round glossy white-lavender helmet + crown top dome
  makeMesh(new SphereGeometry(1, 48, 40), matHelmet, headGroup, [0, 0, 0], [0.72, 0.62, 0.64]);
  makeMesh(new SphereGeometry(0.1, 20, 16), matHelmet, headGroup, [0, 0.6, 0], [1.4, 0.7, 1.2]);

  // Wide rounded dark metallic visor + tilted soft specular shine
  makeMesh(squircleSphere(0.62), matVisor, headGroup, [0, -0.02, 0.3], [0.6, 0.45, 0.42]);
  const shineMat = trackMat(
    new MeshBasicMaterial({
      color: 0xffffff,
      transparent: true,
      opacity: 0.16,
      depthWrite: false,
    }),
  );
  const shine = makeMesh(
    new CircleGeometry(1, 28),
    shineMat,
    headGroup,
    [-0.3, 0.26, 0.715],
    [0.13, 0.04, 1],
  );
  shine.rotation.z = 0.35;

  // Eyes: vertical glowing violet ovals + inner cores + ULW_ALPHA-safe glow sprites
  const eyeGroups = [];
  const eyeGlowTex = trackTex(createGlowTexture('176,108,255'));
  const eyeGlowMat = trackMat(
    new SpriteMaterial({
      map: eyeGlowTex,
      transparent: true,
      depthWrite: false,
      blending: CustomBlending,
      blendEquation: AddEquation,
      blendSrc: SrcAlphaFactor,
      blendDst: OneFactor,
      blendSrcAlpha: OneFactor,
      blendDstAlpha: OneMinusSrcAlphaFactor,
    }),
  );
  const eyeOuterGeo = trackGeo(new CapsuleGeometry(0.055, 0.12, 8, 16));
  const eyeCoreGeo = trackGeo(new CapsuleGeometry(0.03, 0.08, 8, 16));

  for (const side of [-1, 1]) {
    const eye = new Group();
    eye.position.set(side * 0.2, 0.0, 0.7);
    headGroup.add(eye);

    const outer = new Mesh(eyeOuterGeo, matEye);
    outer.scale.set(1, 1, 0.45);
    eye.add(outer);

    const core = new Mesh(eyeCoreGeo, matEyeCore);
    core.position.set(0, 0, 0.012);
    core.scale.set(1, 1, 0.45);
    eye.add(core);

    const glow = new Sprite(eyeGlowMat);
    glow.scale.set(0.45, 0.56, 1);
    glow.position.z = 0.028;
    eye.add(glow);

    eyeGroups.push(eye);
  }

  // Subtle futuristic equalizer bars on lower visor (pulse with TTS RMS amplitude in 'talking')
  const mouthBarMeshes = [];
  const barGeo = trackGeo(new CapsuleGeometry(0.008, 0.032, 4, 8));
  for (let i = 0; i < 5; i += 1) {
    const mx = (i - 2) * 0.046;
    const bar = new Mesh(barGeo, matMouthBar);
    bar.position.set(mx, -0.2, 0.708 - Math.abs(mx) * 0.06);
    bar.scale.set(1, 0.24, 0.5);
    headGroup.add(bar);
    mouthBarMeshes.push(bar);
  }

  // Ear cups (white cylinder + glowing blue disc + white torus ring + ice-blue center dot)
  const earDotMat = trackMat(new MeshBasicMaterial({ color: 0xbfe0ff }));
  for (const side of [-1, 1]) {
    const cup = makeMesh(
      new CylinderGeometry(0.25, 0.25, 0.16, 36),
      matWhite,
      headGroup,
      [side * 0.76, -0.02, 0],
    );
    cup.rotation.z = Math.PI / 2;

    const blue = makeMesh(
      new CylinderGeometry(0.185, 0.185, 0.03, 36),
      matBlue,
      headGroup,
      [side * 0.845, -0.02, 0],
    );
    blue.rotation.z = Math.PI / 2;

    const ring = makeMesh(
      new TorusGeometry(0.19, 0.018, 12, 36),
      matWhite,
      headGroup,
      [side * 0.845, -0.02, 0],
    );
    ring.rotation.y = Math.PI / 2;

    const dot = makeMesh(
      new CircleGeometry(0.06, 20),
      earDotMat,
      headGroup,
      [side * 0.862, -0.02, 0],
    );
    dot.rotation.y = (side * Math.PI) / 2;
  }

  // ===== NECK =====
  const neck = makeMesh(new CapsuleGeometry(0.06, 0.2, 8, 16), matBlue, bodyGroup, [0, 0.84, 0]);
  neck.rotation.z = Math.PI / 2;

  // ===== BODY =====
  makeMesh(new CapsuleGeometry(0.22, 0.14, 8, 24), matSuit, bodyGroup, [0, 0.52, 0]);
  makeMesh(new SphereGeometry(1, 20, 16), matNavy, bodyGroup, [0, 0.38, 0.1], [0.2, 0.1, 0.14]);
  makeMesh(new CircleGeometry(0.045, 24), matBlue, bodyGroup, [0, 0.56, 0.223]);

  const chestLight = new PointLight(accentTarget, 0.65, 1.5);
  chestLight.position.set(0, 0.56, 0.36);
  bodyGroup.add(chestLight);

  // ===== ARMS (pivoted at shoulders) =====
  const armShoulderGeo = trackGeo(new SphereGeometry(0.1, 20, 18));
  const armSleeveGeo = trackGeo(new CapsuleGeometry(0.07, 0.16, 8, 16));
  const armHandGeo = trackGeo(new SphereGeometry(0.09, 20, 18));

  const leftArmPivot = new Group();
  leftArmPivot.position.set(-0.28, 0.64, 0);
  leftArmPivot.rotation.z = -0.4;
  bodyGroup.add(leftArmPivot);

  const rightArmPivot = new Group();
  rightArmPivot.position.set(0.28, 0.64, 0);
  rightArmPivot.rotation.z = 0.4;
  bodyGroup.add(rightArmPivot);

  for (const pivot of [leftArmPivot, rightArmPivot]) {
    pivot.add(new Mesh(armShoulderGeo, matWhite));
    const sleeve = new Mesh(armSleeveGeo, matPurple);
    sleeve.position.set(0, -0.17, 0);
    pivot.add(sleeve);
    const hand = new Mesh(armHandGeo, matWhite);
    hand.position.set(0, -0.35, 0);
    pivot.add(hand);
  }

  // ===== LEGS + BOOTS (pivoted at hip y = 0.30 for natural drag dangle) =====
  const legGroup = new Group();
  legGroup.position.set(0, 0.3, 0);
  bodyGroup.add(legGroup);

  const legGeo = trackGeo(new CapsuleGeometry(0.08, 0.05, 8, 16));
  const bootGeo = trackGeo(new SphereGeometry(1, 24, 20));
  const ankleGeo = trackGeo(new TorusGeometry(0.095, 0.015, 10, 28));

  for (const side of [-1, 1]) {
    const leg = new Mesh(legGeo, matNavy);
    leg.position.set(side * 0.11, -0.1, 0);
    legGroup.add(leg);

    const boot = new Mesh(bootGeo, matWhite);
    boot.position.set(side * 0.11, -0.2, 0.03);
    boot.scale.set(0.13, 0.085, 0.17);
    legGroup.add(boot);

    const band = new Mesh(ankleGeo, matBlue);
    band.position.set(side * 0.11, -0.13, 0);
    band.rotation.x = Math.PI / 2;
    legGroup.add(band);
  }

  // ===== THINKING ORBITING ORBS =====
  const thinkGroup = new Group();
  thinkGroup.position.set(0, 2.24, 0);
  thinkGroup.visible = false;
  bodyGroup.add(thinkGroup);

  const thinkOrbGeo = trackGeo(new SphereGeometry(0.045, 12, 10));
  for (let i = 0; i < 3; i += 1) {
    const ang = (i * Math.PI * 2) / 3;
    const orb = new Mesh(thinkOrbGeo, matThinkOrb);
    orb.position.set(Math.cos(ang) * 0.34, Math.sin(ang * 2) * 0.035, Math.sin(ang) * 0.34);
    thinkGroup.add(orb);
  }

  // ===== WORKING HOLOGRAPHIC HALO =====
  const workGroup = new Group();
  workGroup.position.set(0, 0.72, -0.22);
  workGroup.visible = false;
  bodyGroup.add(workGroup);

  const haloTorus = new Mesh(trackGeo(new TorusGeometry(0.76, 0.018, 8, 36)), matHalo);
  haloTorus.rotation.x = Math.PI * 0.36;
  workGroup.add(haloTorus);

  const workPipGeo = trackGeo(new BoxGeometry(0.065, 0.065, 0.065));
  for (let i = 0; i < 4; i += 1) {
    const ang = (i * Math.PI) / 2;
    const pip = new Mesh(workPipGeo, matHalo);
    pip.position.set(Math.cos(ang) * 0.76, 0, Math.sin(ang) * 0.76);
    workGroup.add(pip);
  }

  function setAccentColor(hex) {
    applyThemeHex(hex);
    matBlue.color.copy(accentTarget);
    matBlue.emissive.copy(accentTarget);
    matEye.color.copy(eyeTarget);
    matMouthBar.color.copy(accentTarget);
    matThinkOrb.color.copy(eyeTarget);
    matHalo.color.copy(accentTarget);
    chestLight.color.copy(accentTarget);
  }

  function applyPose(pose) {
    hoverGroup.position.y = pose.hoverY;
    hoverGroup.scale.set(pose.scaleX, pose.scaleY, pose.scaleZ);

    // Shadow reacts smoothly to hover height
    const hFactor = Math.max(0.65, Math.min(1.18, 1.0 - pose.hoverY * 1.35));
    shadowMesh.scale.set(hFactor * pose.scaleX, hFactor, 1);
    shadowMat.opacity = Math.max(0.14, 0.48 - pose.hoverY * 1.1);

    bodyGroup.rotation.set(pose.bodyPitch, pose.bodyYaw, pose.bodyRoll);
    headGroup.rotation.set(pose.headPitch, pose.headYaw, pose.headRoll);

    // Map stateMachine arm rolls relative to the natural +-0.40 rest stance
    leftArmPivot.rotation.set(pose.leftArmPitch, 0, -0.26 - pose.leftArmRoll);
    rightArmPivot.rotation.set(pose.rightArmPitch, 0, 0.26 - pose.rightArmRoll);

    legGroup.rotation.set(pose.legDangleX, 0, pose.legDangleZ);

    // Eyes track cursor & blink cleanly
    const eo = Math.max(0.08, pose.eyeOpen);
    const es = pose.eyeScale;
    for (let i = 0; i < 2; i += 1) {
      const side = i === 0 ? -1 : 1;
      const eye = eyeGroups[i];
      eye.position.x = side * 0.2 + pose.eyeOffsetX;
      eye.position.y = 0.0 + pose.eyeOffsetY;
      eye.scale.set(es, es * eo, 1);
    }

    const eyeIntensity = pose.sleeping ? 0.55 : Math.min(1.25, 0.85 + pose.eyeGlow * 0.25);
    matEye.color.copy(eyeTarget).multiplyScalar(eyeIntensity);
    eyeGlowMat.opacity = pose.sleeping ? 0.25 : Math.max(0.1, Math.min(0.95, eo * 0.85));

    const emissiveLevel = pose.sleeping ? 0.45 : 0.95 + pose.corePulse * 0.55 + pose.earPulse * 0.25;
    matBlue.emissiveIntensity = emissiveLevel;
    chestLight.intensity = 0.35 + pose.corePulse * 0.7;

    // Equalizer visor voice bars (subtle dim dots at rest, crisp pulse during speech)
    matMouthBar.opacity = pose.state === 'talking' ? 0.92 : pose.state === 'listening' ? 0.45 : 0.16;
    for (let i = 0; i < 5; i += 1) {
      const lvl = pose.mouthBars[i] || 0.08;
      mouthBarMeshes[i].scale.y = Math.max(0.14, lvl * 1.35);
    }

    // Thinking orbs
    if (pose.thinkRingAlpha > 0.02) {
      thinkGroup.visible = true;
      thinkGroup.rotation.y = pose.thinkRingAngle;
      matThinkOrb.opacity = Math.min(0.92, pose.thinkRingAlpha * 0.92);
    } else {
      thinkGroup.visible = false;
    }

    // Working holographic halo
    if (pose.workHaloAlpha > 0.02) {
      workGroup.visible = true;
      workGroup.rotation.y = pose.workHaloAngle;
      workGroup.rotation.z = Math.sin(pose.workHaloAngle * 0.5) * 0.16;
      matHalo.opacity = Math.min(0.85, pose.workHaloAlpha * 0.8);
    } else {
      workGroup.visible = false;
    }
  }

  function dispose() {
    for (const g of geometries) {
      g.dispose();
    }
    for (const m of materials) {
      m.dispose();
    }
    for (const t of textures) {
      t.dispose();
    }
  }

  return {
    root,
    applyPose,
    setAccentColor,
    dispose,
  };
}
