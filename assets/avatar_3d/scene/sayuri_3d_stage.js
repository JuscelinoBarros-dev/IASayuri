import * as THREE from "/avatar3d/vendor/three/three.module.js";
import { GLTFLoader } from "/avatar3d/vendor/three/examples/jsm/loaders/GLTFLoader.js";

const POSTURE_PRESETS = {
  standing: { yOffset: 0.0, cameraY: 1.05, targetY: 0.92, bodyTiltX: 0.0, yawOffset: 0.0, scaleY: 1.0, motion: "idle" },
  sitting: { yOffset: -0.22, cameraY: 0.92, targetY: 0.82, bodyTiltX: 0.04, yawOffset: 0.0, scaleY: 0.88, motion: "idle" },
  turned_back: { yOffset: 0.0, cameraY: 1.05, targetY: 0.92, bodyTiltX: 0.02, yawOffset: Math.PI, scaleY: 1.0, motion: "glance_back" },
  crouching: { yOffset: -0.34, cameraY: 0.80, targetY: 0.70, bodyTiltX: 0.24, yawOffset: 0.0, scaleY: 0.78, motion: "crouch_pulse" },
  jumping: { yOffset: 0.05, cameraY: 1.12, targetY: 0.96, bodyTiltX: -0.04, yawOffset: 0.0, scaleY: 1.02, motion: "jump_loop" },
  dancing: { yOffset: -0.04, cameraY: 1.04, targetY: 0.90, bodyTiltX: 0.05, yawOffset: 0.0, scaleY: 0.96, motion: "dance_groove" },
  all_fours: { yOffset: -0.42, cameraY: 0.72, targetY: 0.60, bodyTiltX: 0.68, yawOffset: 0.0, scaleY: 0.72, motion: "all_fours_shift" },
  custom: { yOffset: -0.06, cameraY: 1.02, targetY: 0.90, bodyTiltX: 0.02, yawOffset: 0.0, scaleY: 0.97, motion: "idle" },
};

const EMOTION_PRESETS = {
  neutra: {
    tiltX: 0.0,
    tiltZ: 0.0,
    headPitch: 0.0,
    breathSpeed: 2.0,
    accentHex: 0xcba6f7,
    mouthBase: 0.12,
  },
  charmosa: {
    tiltX: 0.04,
    tiltZ: -0.06,
    headPitch: 0.06,
    breathSpeed: 2.4,
    accentHex: 0xf5c2e7,
    mouthBase: 0.22,
  },
  manhosa: {
    tiltX: 0.07,
    tiltZ: 0.08,
    headPitch: 0.11,
    breathSpeed: 1.6,
    accentHex: 0xfab387,
    mouthBase: 0.16,
  },
  determinada: {
    tiltX: -0.04,
    tiltZ: 0.0,
    headPitch: -0.05,
    breathSpeed: 2.8,
    accentHex: 0x89b4fa,
    mouthBase: 0.18,
  },
};

export class Sayuri3DStage {
  constructor(containerEl, options = {}) {
    this.container = containerEl;
    this.wardrobeUrl = options.wardrobeUrl || "/avatar3d/wardrobe/wardrobe.json";
    this.emotion = "neutra";
    this.outfitId = "base_only";
    this.baseVariant = "gotic";
    this.posture = "standing";
    this.zoomLevel = 1.0;
    this._variantTransitionToken = 0;
    this.speaking = false;
    this.mouthOpen = 0;
    this.clock = new THREE.Clock();
    this.loader = new GLTFLoader();
    this.outfits = [];
    this.customOutfitGroup = null;
    this.customOutfitUrl = null;
    this.analyser = null;
    this.freqData = null;
    this.audioCtx = null;

    this._initScene();
    this._buildBaseBody();
    this._buildWardrobeLayers();
    this._loadWardrobeManifest();
    this._bindResize();
    this._animate();
  }

  _initScene() {
    const width = Math.max(160, this.container.clientWidth || 220);
    const height = Math.max(160, this.container.clientHeight || 220);

    this.scene = new THREE.Scene();
    this.camera = new THREE.PerspectiveCamera(32, width / height, 0.1, 50);
    this.camera.position.set(0, 1.18, 3.65);
    this.camera.lookAt(0, 1.08, 0);

    this.renderer = new THREE.WebGLRenderer({ antialias: true, alpha: true, powerPreference: "high-performance" });
    this.renderer.setSize(width, height);
    this.renderer.setPixelRatio(Math.min(window.devicePixelRatio || 1, 2));
    this.renderer.outputColorSpace = THREE.SRGBColorSpace;
    this.renderer.toneMapping = THREE.ACESFilmicToneMapping;
    this.renderer.toneMappingExposure = 1.0;
    this.container.innerHTML = "";
    this.container.appendChild(this.renderer.domElement);

    try {
      const pmrem = new THREE.PMREMGenerator(this.renderer);
      const envScene = new THREE.Scene();
      envScene.background = new THREE.Color(0x3a3548);
      const topSoft = new THREE.DirectionalLight(0xffffff, 1.1);
      topSoft.position.set(0, 5, 3);
      const lowSoft = new THREE.DirectionalLight(0xd9d2e9, 0.65);
      lowSoft.position.set(0, -3, 2);
      envScene.add(topSoft, lowSoft);
      const envRT = pmrem.fromScene(envScene, 0.04);
      this.scene.environment = envRT.texture;
      pmrem.dispose();
    } catch (_) {
      // Fallback seguro caso PMREMGenerator falhe
    }

    const ambient = new THREE.AmbientLight(0xffffff, 0.75);
    const keyLight = new THREE.DirectionalLight(0xf5e0dc, 1.1);
    keyLight.position.set(1.8, 3.0, 2.5);
    const rimLight = new THREE.DirectionalLight(0xcba6f7, 0.65);
    rimLight.position.set(-2.0, 1.5, -1.5);
    this.scene.add(ambient, keyLight, rimLight);
    this.rimLight = rimLight;
  }

  _buildBaseBody() {
    this.avatarRoot = new THREE.Group();
    this.baseBodyGroup = new THREE.Group();
    this.placeholderGroup = new THREE.Group();
    this.headGroup = new THREE.Group();
    this.headGroup.position.set(0, 1.56, 0);

    const skinMat = new THREE.MeshStandardMaterial({
      color: 0xf2cdcd,
      roughness: 0.65,
      metalness: 0.05,
    });

    const torso = new THREE.Mesh(new THREE.CylinderGeometry(0.21, 0.175, 0.68, 24), skinMat);
    torso.position.set(0, 1.05, 0);

    const head = new THREE.Mesh(new THREE.SphereGeometry(0.185, 24, 24), skinMat);
    head.scale.set(0.95, 1.05, 0.95);

    const eyeMat = new THREE.MeshStandardMaterial({ color: 0x1e1e2e, roughness: 0.3 });
    const leftEye = new THREE.Mesh(new THREE.SphereGeometry(0.025, 12, 12), eyeMat);
    leftEye.position.set(-0.062, 0.02, 0.165);
    const rightEye = leftEye.clone();
    rightEye.position.x = 0.062;

    const mouthMat = new THREE.MeshStandardMaterial({ color: 0xd96b88, roughness: 0.4 });
    this.mouthMesh = new THREE.Mesh(new THREE.BoxGeometry(0.062, 0.018, 0.02), mouthMat);
    this.mouthMesh.position.set(0, -0.062, 0.17);

    this.headGroup.add(head, leftEye, rightEye, this.mouthMesh);
    this.placeholderGroup.add(torso, this.headGroup);
    this.baseBodyGroup.add(this.placeholderGroup);
    this.avatarRoot.add(this.baseBodyGroup);
    this.scene.add(this.avatarRoot);
  }

  _fitModelToStage(model) {
    try {
      model.updateMatrixWorld(true);
      const box = new THREE.Box3().setFromObject(model);
      if (box.isEmpty()) return;
      const size = new THREE.Vector3();
      box.getSize(size);

      const heightRef = size.y > 0.001 ? size.y : Math.max(size.x, size.y, size.z);
      if (heightRef > 0.001 && (heightRef < 1.2 || heightRef > 2.4)) {
        const factor = 1.7 / heightRef;
        model.scale.multiplyScalar(factor);
        model.updateMatrixWorld(true);
      }

      const fittedBox = new THREE.Box3().setFromObject(model);
      const fittedCenter = new THREE.Vector3();
      fittedBox.getCenter(fittedCenter);

      model.position.x -= fittedCenter.x;
      model.position.z -= fittedCenter.z;
      model.position.y -= fittedBox.min.y;
      model.updateMatrixWorld(true);

      this.resizeToContainer();
      this.setFraming("full");
    } catch (e) {
      console.warn("[Sayuri3D] Falha ao ajustar bounds:", e);
    }
  }

  async _tryLoadBaseMesh(url, { replaceExisting = false } = {}) {
    if (!url) return;
    try {
      console.info("[Sayuri3D] Carregando malha base:", url);
      const gltf = await this.loader.loadAsync(url);
      if (!gltf || !gltf.scene) return;
      this.placeholderGroup.visible = false;
      const model = gltf.scene;
      model.name = "sayuri_base_gltf";
      model.traverse((obj) => {
        if (obj.isMesh && obj.material) {
          const mats = Array.isArray(obj.material) ? obj.material : [obj.material];
          mats.forEach((mat) => {
            if ("envMapIntensity" in mat) {
              mat.envMapIntensity = 0.55;
            }
            mat.needsUpdate = true;
          });
        }
      });
      if (replaceExisting) {
        const prevModels = this.baseBodyGroup.children.filter((ch) => ch !== this.placeholderGroup);
        prevModels.forEach((ch) => this.baseBodyGroup.remove(ch));
      }
      this._fitModelToStage(model);
      this.baseBodyGroup.add(model);
      console.info("[Sayuri3D] Malha base carregada:", url);
    } catch (err) {
      console.warn("[Sayuri3D] Falha ao carregar malha base:", url, err);
      this.placeholderGroup.visible = true;
      this._setGroupOpacity(this.baseBodyGroup, 1);
    }
  }

  async _tryLoadOutfitMesh(url) {
    if (!url) {
      if (this.customOutfitGroup) {
        this.wardrobeGroup.remove(this.customOutfitGroup);
        this.customOutfitGroup = null;
        this.customOutfitUrl = null;
      }
      return;
    }
    if (this.customOutfitUrl === url && this.customOutfitGroup) {
      this.customOutfitGroup.visible = true;
      return;
    }
    try {
      const gltf = await this.loader.loadAsync(url);
      if (!gltf || !gltf.scene) return;
      if (this.customOutfitGroup) {
        this.wardrobeGroup.remove(this.customOutfitGroup);
      }
      this.customOutfitGroup = gltf.scene;
      this.customOutfitUrl = url;
      this.wardrobeGroup.add(this.customOutfitGroup);
    } catch (_) {
      // Ignora ausência de malha externa até o arquivo existir
    }
  }

  _buildWardrobeLayers() {
    this.wardrobeGroup = new THREE.Group();
    this.wardrobeGroup.visible = false;
    this.layerMeshes = {};

    const topCasual = new THREE.Mesh(
      new THREE.CylinderGeometry(0.218, 0.185, 0.32, 24, 1, true),
      new THREE.MeshStandardMaterial({ color: 0x89b4fa, side: THREE.DoubleSide, roughness: 0.7 })
    );
    topCasual.position.set(0, 1.22, 0);

    const bottomCasual = new THREE.Mesh(
      new THREE.CylinderGeometry(0.185, 0.205, 0.36, 24, 1, true),
      new THREE.MeshStandardMaterial({ color: 0x45475a, side: THREE.DoubleSide, roughness: 0.8 })
    );
    bottomCasual.position.set(0, 0.88, 0);

    const vestidoCharme = new THREE.Mesh(
      new THREE.CylinderGeometry(0.215, 0.26, 0.64, 24, 1, true),
      new THREE.MeshStandardMaterial({ color: 0xf38ba8, side: THREE.DoubleSide, roughness: 0.45 })
    );
    vestidoCharme.position.set(0, 1.04, 0);

    const acessorioCharme = new THREE.Mesh(
      new THREE.TorusGeometry(0.105, 0.011, 10, 24),
      new THREE.MeshStandardMaterial({ color: 0xf9e2af, metalness: 0.6, roughness: 0.25 })
    );
    acessorioCharme.rotation.x = Math.PI / 2;
    acessorioCharme.position.set(0, 1.37, 0);

    const conjuntoNoturno = new THREE.Mesh(
      new THREE.CylinderGeometry(0.22, 0.21, 0.66, 24, 1, true),
      new THREE.MeshStandardMaterial({ color: 0x313244, side: THREE.DoubleSide, roughness: 0.35 })
    );
    conjuntoNoturno.position.set(0, 1.05, 0);

    this.layerMeshes = {
      top_casual: topCasual,
      bottom_casual: bottomCasual,
      vestido_charme: vestidoCharme,
      acessorio_charme: acessorioCharme,
      conjunto_noturno: conjuntoNoturno,
    };

    Object.values(this.layerMeshes).forEach((mesh) => {
      mesh.visible = false;
      this.wardrobeGroup.add(mesh);
    });

    this.avatarRoot.add(this.wardrobeGroup);
  }

  async _loadWardrobeManifest() {
    try {
      const res = await fetch(this.wardrobeUrl, { cache: "no-store" });
      if (!res.ok) return;
      const data = await res.json();
      const goticUrl = data.gotic_mesh_url || "/avatar3d/base/sayuri_base_gotic_170.glb";
      const adultUrl = data.adult_mesh_url || data.base_mesh_url || "/avatar3d/base/sayuri_base_170.glb";
      this._variantUrls = { gotic: goticUrl, adulto: adultUrl, base: adultUrl };
      await this.setBaseVariant("gotic", { smooth: false });
      if (Array.isArray(data.outfits)) {
        this.outfits = data.outfits;
        this.setOutfit(data.default_outfit || "base_only");
      }
    } catch (_) {
      this.setOutfit("base_only");
    }
  }

  setOutfit(outfitId) {
    this.outfitId = outfitId || "base_only";
    const found = this.outfits.find((o) => o.id === this.outfitId);
    const activeLayers = new Set(found && Array.isArray(found.layers) ? found.layers : []);
    let hasVisibleLayer = false;
    Object.entries(this.layerMeshes).forEach(([key, mesh]) => {
      const isActive = activeLayers.has(key);
      mesh.visible = isActive;
      if (isActive) hasVisibleLayer = true;
    });
    if (this.wardrobeGroup) {
      this.wardrobeGroup.visible = hasVisibleLayer;
    }
    if (found && found.mesh_url) {
      const urlLower = String(found.mesh_url).toLowerCase();
      if (this._variantUrls) {
        if (this.outfitId === "gotic_170" || urlLower.includes("gotic")) {
          this._variantUrls.gotic = found.mesh_url;
          if (typeof this.setBaseVariant === "function") {
            this.setBaseVariant("gotic", { smooth: false });
          }
          return;
        }
        if (this.outfitId === "base_only" || urlLower.includes("base_170")) {
          this._variantUrls.adulto = found.mesh_url;
          this._variantUrls.base = found.mesh_url;
          if (typeof this.setBaseVariant === "function") {
            this.setBaseVariant("adulto", { smooth: false });
          }
          return;
        }
      }
      this._tryLoadOutfitMesh(found.mesh_url);
    } else {
      this._tryLoadOutfitMesh(null);
    }
  }

  setEmotion(emotion) {
    this.emotion = EMOTION_PRESETS[emotion] ? emotion : "neutra";
    const preset = EMOTION_PRESETS[this.emotion];
    if (this.rimLight) {
      this.rimLight.color.setHex(preset.accentHex);
    }
  }

  setSpeaking(active) {
    this.speaking = Boolean(active);
  }

  attachAudioElement(audioEl) {
    if (!audioEl || this.analyser) return;
    try {
      const AudioCtx = window.AudioContext || window.webkitAudioContext;
      if (!AudioCtx) return;
      this.audioCtx = new AudioCtx();
      const src = this.audioCtx.createMediaElementSource(audioEl);
      this.analyser = this.audioCtx.createAnalyser();
      this.analyser.fftSize = 128;
      src.connect(this.analyser);
      this.analyser.connect(this.audioCtx.destination);
      this.freqData = new Uint8Array(this.analyser.frequencyBinCount);
    } catch (_) {
      this.analyser = null;
    }
  }

  _computeMouthLevel(elapsed) {
    if (this.analyser && this.freqData && this.audioCtx && this.audioCtx.state === "running") {
      this.analyser.getByteFrequencyData(this.freqData);
      let sum = 0;
      const bins = Math.min(20, this.freqData.length);
      for (let i = 0; i < bins; i++) sum += this.freqData[i];
      const norm = Math.min(1, (sum / (bins * 255)) * 2.4);
      if (norm > 0.04) return norm;
    }
    if (this.speaking) {
      return Math.max(0.15, (Math.sin(elapsed * 14.0) * 0.5 + 0.5) * 0.85);
    }
    return 0.05;
  }


  setFraming(modeOrZoom = "full") {
    if (!this.camera) return;
    if (modeOrZoom === "bust") {
      this.camera.position.set(0, 1.48, 1.35);
      this.camera.lookAt(0, 1.44, 0);
      return;
    }
    if (modeOrZoom === "full") {
      this.camera.position.set(0, 1.05, 3.85);
      this.camera.lookAt(0, 0.92, 0);
      return;
    }
    const zoom = Math.max(0.4, Math.min(2.5, Number(modeOrZoom) || 1));
    this.zoomLevel = zoom;
    const pose = POSTURE_PRESETS[this.posture] || POSTURE_PRESETS.standing;
    const baseZ = 3.85 / zoom;
    this.camera.position.set(0, pose.cameraY, baseZ);
    this.camera.lookAt(0, pose.targetY, 0);
  }

  resizeToContainer() {
    if (!this.container || !this.renderer || !this.camera) return;
    const w = Math.max(120, this.container.clientWidth || 220);
    const h = Math.max(120, this.container.clientHeight || 220);
    this.camera.aspect = w / h;
    this.camera.updateProjectionMatrix();
    this.renderer.setSize(w, h);
  }

  _ensureMotionState() {
    if (!this._learnedPoses) this._learnedPoses = {};
    if (!this._motionContext) {
      this._motionContext = { hasOthers: false, isTechnical: false, intimateAllowed: true };
    }
    if (!this._motionAnim) {
      this._motionAnim = { yaw: 0.0, swayX: 0.0, scaleY: 1.0, jumpOffsetY: 0.0, extraTiltX: 0.0 };
    }
  }

  setContextAwareness(ctx = {}) {
    this._ensureMotionState();
    this._motionContext = {
      hasOthers: Boolean(ctx.hasOthers || ctx.thirdPartyPresent || ctx.publicContext),
      isTechnical: Boolean(ctx.isTechnical || ctx.technicalMode),
      intimateAllowed: ctx.intimateAllowed !== false,
    };
    return this._motionContext;
  }

  learnPose(name, spec = {}) {
    this._ensureMotionState();
    const cleanName = String(name || "").trim().toLowerCase().replace(/[^a-z0-9_-]+/g, "_");
    if (!cleanName) return null;
    const entry = {
      yOffset: typeof spec.yOffset === "number" ? spec.yOffset : 0.0,
      cameraY: typeof spec.cameraY === "number" ? spec.cameraY : 1.02,
      targetY: typeof spec.targetY === "number" ? spec.targetY : 0.90,
      bodyTiltX: typeof spec.bodyTiltX === "number" ? spec.bodyTiltX : 0.0,
      yawOffset: typeof spec.yawOffset === "number" ? spec.yawOffset : 0.0,
      scaleY: typeof spec.scaleY === "number" ? spec.scaleY : 1.0,
      motion: typeof spec.motion === "string" ? spec.motion : "idle",
      intimate: Boolean(spec.intimate),
    };
    this._learnedPoses[cleanName] = entry;
    return { name: cleanName, ...entry };
  }

  applyLearnedPose(name) {
    this._ensureMotionState();
    const cleanName = String(name || "").trim().toLowerCase().replace(/[^a-z0-9_-]+/g, "_");
    const entry = this._learnedPoses[cleanName];
    if (!entry) return this.setPosture("standing");
    if (entry.intimate && (this._motionContext.hasOthers || this._motionContext.isTechnical || !this._motionContext.intimateAllowed)) {
      return this.setPosture("standing");
    }
    POSTURE_PRESETS[cleanName] = {
      yOffset: entry.yOffset,
      cameraY: entry.cameraY,
      targetY: entry.targetY,
      bodyTiltX: entry.bodyTiltX,
      yawOffset: entry.yawOffset,
      scaleY: entry.scaleY,
      motion: entry.motion,
    };
    this.posture = cleanName;
    return this.posture;
  }

  setPosture(posture = "standing", opts = {}) {
    this._ensureMotionState();
    const rawKey = String(posture || "standing").toLowerCase().trim();
    const intimatePoses = new Set(["all_fours", "turned_back"]);
    if (
      (opts.intimate || intimatePoses.has(rawKey)) &&
      (this._motionContext.hasOthers || this._motionContext.isTechnical || !this._motionContext.intimateAllowed)
    ) {
      this.posture = "standing";
      return this.posture;
    }
    const key = POSTURE_PRESETS[rawKey] ? rawKey : "standing";
    this.posture = key;
    return this.posture;
  }

  _bindWheelZoom() {
    if (!this.container || typeof this.container.addEventListener !== "function") return;
    this.container.addEventListener(
      "wheel",
      (ev) => {
        if (typeof ev.preventDefault === "function") ev.preventDefault();
        const delta = ev.deltaY > 0 ? -0.12 : 0.12;
        const nextZoom = Math.max(0.4, Math.min(2.5, Number((this.zoomLevel + delta).toFixed(2))));
        this.zoomLevel = nextZoom;
        this.setFraming(nextZoom);
      },
      { passive: false }
    );
  }

  _bindResize() {
    this._bindWheelZoom();
    window.addEventListener("resize", () => this.resizeToContainer());
    if (typeof ResizeObserver !== "undefined" && this.container) {
      const ro = new ResizeObserver(() => this.resizeToContainer());
      ro.observe(this.container);
    }
  }

  _animate = () => {
    requestAnimationFrame(this._animate);
    const elapsed = this.clock.getElapsedTime();
    const preset = EMOTION_PRESETS[this.emotion] || EMOTION_PRESETS.neutra;

    this._ensureMotionState();
    const m = this._motionAnim;
    const mode = preset.motion || "idle";
    let targetYaw = preset.yawOffset || 0.0;
    let targetSwayX = 0.0;
    let targetScaleY = preset.scaleY || 1.0;
    let targetJumpY = 0.0;
    let targetExtraTiltX = preset.bodyTiltX || 0.0;

    if (mode === "dance_groove") {
      targetSwayX = Math.sin(elapsed * 3.4) * 0.14;
      targetYaw += Math.sin(elapsed * 2.2) * 0.45;
      targetJumpY = Math.abs(Math.sin(elapsed * 4.4)) * 0.06;
      targetScaleY = 0.95 + Math.abs(Math.sin(elapsed * 4.4)) * 0.05;
      targetExtraTiltX += Math.sin(elapsed * 3.4) * 0.06;
    } else if (mode === "jump_loop") {
      const cycle = Math.abs(Math.sin(elapsed * 3.2));
      targetJumpY = cycle * 0.24;
      targetScaleY = 0.88 + cycle * 0.16;
    } else if (mode === "crouch_pulse") {
      targetJumpY = Math.sin(elapsed * 2.4) * 0.025;
      targetScaleY = 0.77 + Math.sin(elapsed * 2.4) * 0.02;
    } else if (mode === "all_fours_shift") {
      targetSwayX = Math.sin(elapsed * 1.9) * 0.05;
      targetJumpY = Math.sin(elapsed * 2.2) * 0.02;
    } else if (mode === "glance_back") {
      targetYaw += Math.sin(elapsed * 1.1) * 0.14;
    } else {
      targetSwayX = Math.sin(elapsed * 1.25) * 0.025;
      targetYaw += Math.sin(elapsed * 0.85) * 0.06;
    }

    m.yaw = THREE.MathUtils.lerp(m.yaw, targetYaw, 0.08);
    m.swayX = THREE.MathUtils.lerp(m.swayX, targetSwayX, 0.08);
    m.scaleY = THREE.MathUtils.lerp(m.scaleY, targetScaleY, 0.08);
    m.jumpOffsetY = THREE.MathUtils.lerp(m.jumpOffsetY, targetJumpY, 0.12);
    m.extraTiltX = THREE.MathUtils.lerp(m.extraTiltX, targetExtraTiltX, 0.08);

    const breath = Math.sin(elapsed * preset.breathSpeed) * 0.015;
    this.avatarRoot.position.x = m.swayX;
    this.avatarRoot.position.y = (preset.yOffset || 0.0) + m.jumpOffsetY + breath;
    this.avatarRoot.scale.y = m.scaleY;
    this.avatarRoot.rotation.y = m.yaw;
    this.avatarRoot.rotation.x = THREE.MathUtils.lerp(this.avatarRoot.rotation.x, preset.tiltX + m.extraTiltX, 0.08);
    this.avatarRoot.rotation.z = THREE.MathUtils.lerp(this.avatarRoot.rotation.z, preset.tiltZ, 0.08);

    this.mouthOpen = THREE.MathUtils.lerp(this.mouthOpen, this._computeMouthLevel(elapsed), 0.25);
    this.headGroup.rotation.x = preset.headPitch + Math.sin(elapsed * 1.4) * 0.02;
    this.mouthMesh.scale.y = 0.6 + this.mouthOpen * 2.4;
    this.mouthMesh.scale.x = 0.9 + this.mouthOpen * 0.25;

    this.renderer.render(this.scene, this.camera);
  };

  _setGroupOpacity(rootObj, opacity) {
    if (!rootObj) return;
    const clamped = Math.max(0, Math.min(1, opacity));
    rootObj.traverse((obj) => {
      if (obj.isMesh && obj.material) {
        const mats = Array.isArray(obj.material) ? obj.material : [obj.material];
        mats.forEach((mat) => {
          if (!("_origTransparent" in mat)) {
            mat._origTransparent = Boolean(mat.transparent);
            mat._origOpacity = typeof mat.opacity === "number" ? mat.opacity : 1.0;
          }
          const needsFade = clamped < 0.999 || mat._origTransparent;
          if (mat.transparent !== needsFade) {
            mat.transparent = needsFade;
            mat.needsUpdate = true;
          }
          mat.opacity = mat._origOpacity * clamped;
        });
      }
    });
  }

  async setBaseVariant(variantKey = "gotic", { smooth = true } = {}) {
    const normalized = (variantKey || "gotic").toLowerCase().trim();
    const targetKey =
      normalized === "exp_rig" || normalized === "experiment"
        ? "exp_rig"
        : (normalized === "adulto" || normalized === "base" || normalized === "intimo")
          ? "adulto"
          : "gotic";
    const urls = {
      ...(this._variantUrls || {}),
      gotic: (this._variantUrls && this._variantUrls.gotic) || "/avatar3d/base/sayuri_base_gotic_170.glb",
      adulto: (this._variantUrls && this._variantUrls.adulto) || "/avatar3d/base/sayuri_base_170.glb",
      exp_rig: "/avatar3d/experiments/sayuri_3d_expression_rig/sayuri_exp_170.glb",
    };
    const url = urls[targetKey] || urls.gotic;
    const token = ++this._variantTransitionToken;

    if (!smooth) {
      this.baseVariant = targetKey;
      this.outfitId = targetKey === "adulto" ? "base_only" : "gotic_170";
      await this._tryLoadBaseMesh(url, { replaceExisting: true });
      this._setGroupOpacity(this.baseBodyGroup, 1);
      if (typeof this.onVariantChange === "function") {
        this.onVariantChange(this.baseVariant, this.outfitId);
      }
      return this.baseVariant;
    }

    const durationMs = 320;
    const start = performance.now();
    await new Promise((resolve) => {
      const stepFadeOut = (now) => {
        if (token !== this._variantTransitionToken) return resolve();
        const t = Math.min(1, (now - start) / durationMs);
        const eased = 1 - Math.pow(1 - t, 2);
        this._setGroupOpacity(this.baseBodyGroup, 1 - eased);
        if (t < 1) {
          requestAnimationFrame(stepFadeOut);
        } else {
          resolve();
        }
      };
      requestAnimationFrame(stepFadeOut);
    });

    if (token !== this._variantTransitionToken) return this.baseVariant;
    this.baseVariant = targetKey;
    this.outfitId = targetKey === "adulto" ? "base_only" : "gotic_170";
    await this._tryLoadBaseMesh(url, { replaceExisting: true });
    this._setGroupOpacity(this.baseBodyGroup, 0);
    if (typeof this.onVariantChange === "function") {
      this.onVariantChange(this.baseVariant, this.outfitId);
    }

    const fadeInStart = performance.now();
    await new Promise((resolve) => {
      const stepFadeIn = (now) => {
        if (token !== this._variantTransitionToken) return resolve();
        const t = Math.min(1, (now - fadeInStart) / durationMs);
        const eased = 1 - Math.pow(1 - t, 2);
        this._setGroupOpacity(this.baseBodyGroup, eased);
        if (t < 1) {
          requestAnimationFrame(stepFadeIn);
        } else {
          this._setGroupOpacity(this.baseBodyGroup, 1);
          resolve();
        }
      };
      requestAnimationFrame(stepFadeIn);
    });

    return this.baseVariant;
  }

}
