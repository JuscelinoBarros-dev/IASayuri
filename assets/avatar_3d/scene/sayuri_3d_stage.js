import * as THREE from "/avatar3d/vendor/three/three.module.js";
import { GLTFLoader } from "/avatar3d/vendor/three/examples/jsm/loaders/GLTFLoader.js";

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
      const box = new THREE.Box3().setFromObject(model);
      if (box.isEmpty()) return;
      const size = new THREE.Vector3();
      const center = new THREE.Vector3();
      box.getSize(size);
      box.getCenter(center);

      // Alinha a base do modelo em y = 0 e centraliza em X/Z
      model.position.x -= center.x;
      model.position.z -= center.z;
      model.position.y -= box.min.y;

      const maxDim = Math.max(size.x, size.y, size.z) || 1.7;
      if (maxDim > 8 || maxDim < 0.15) {
        const scale = 1.7 / maxDim;
        model.scale.multiplyScalar(scale);
      }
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
    Object.entries(this.layerMeshes).forEach(([key, mesh]) => {
      mesh.visible = activeLayers.has(key);
    });
    if (found && found.mesh_url) {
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
    const zoom = Math.max(0.5, Math.min(2.5, Number(modeOrZoom) || 1));
    const baseZ = 3.85 / zoom;
    this.camera.position.set(0, 1.05, baseZ);
    this.camera.lookAt(0, 0.92, 0);
  }

  resizeToContainer() {
    if (!this.container || !this.renderer || !this.camera) return;
    const w = Math.max(120, this.container.clientWidth || 220);
    const h = Math.max(120, this.container.clientHeight || 220);
    this.camera.aspect = w / h;
    this.camera.updateProjectionMatrix();
    this.renderer.setSize(w, h);
  }

  _bindResize() {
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

    const breath = Math.sin(elapsed * preset.breathSpeed) * 0.015;
    this.avatarRoot.position.y = breath;
    this.avatarRoot.rotation.x = THREE.MathUtils.lerp(this.avatarRoot.rotation.x, preset.tiltX, 0.08);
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
    const targetKey = (normalized === "adulto" || normalized === "base" || normalized === "intimo") ? "adulto" : "gotic";
    const urls = this._variantUrls || {
      gotic: "/avatar3d/base/sayuri_base_gotic_170.glb",
      adulto: "/avatar3d/base/sayuri_base_170.glb",
    };
    const url = urls[targetKey] || urls.gotic;
    const token = ++this._variantTransitionToken;

    if (!smooth) {
      this.baseVariant = targetKey;
      await this._tryLoadBaseMesh(url, { replaceExisting: true });
      this._setGroupOpacity(this.baseBodyGroup, 1);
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
    await this._tryLoadBaseMesh(url, { replaceExisting: true });
    this._setGroupOpacity(this.baseBodyGroup, 0);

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
