import * as THREE from "https://cdn.jsdelivr.net/npm/three@0.169.0/build/three.module.js";
import { GLTFLoader } from "https://cdn.jsdelivr.net/npm/three@0.169.0/examples/jsm/loaders/GLTFLoader.js";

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
    this.container.innerHTML = "";
    this.container.appendChild(this.renderer.domElement);

    const ambient = new THREE.AmbientLight(0xffffff, 1.15);
    const keyLight = new THREE.DirectionalLight(0xf5e0dc, 1.65);
    keyLight.position.set(1.8, 3.0, 2.5);
    const rimLight = new THREE.DirectionalLight(0xcba6f7, 0.95);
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

  async _tryLoadBaseMesh(url) {
    if (!url) return;
    try {
      const gltf = await this.loader.loadAsync(url);
      if (!gltf || !gltf.scene) return;
      this.placeholderGroup.visible = false;
      const model = gltf.scene;
      model.name = "sayuri_base_gltf";
      this.baseBodyGroup.add(model);
    } catch (_) {
      // Sem arquivo .glb/.vrm ainda: mantém corpo base provisório sem erro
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
      if (data.base_mesh_url) {
        await this._tryLoadBaseMesh(data.base_mesh_url);
      }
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

  _bindResize() {
    window.addEventListener("resize", () => {
      const w = Math.max(160, this.container.clientWidth || 220);
      const h = Math.max(160, this.container.clientHeight || 220);
      this.camera.aspect = w / h;
      this.camera.updateProjectionMatrix();
      this.renderer.setSize(w, h);
    });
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
}
