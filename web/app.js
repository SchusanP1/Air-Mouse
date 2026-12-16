/* ==========================================================================
   AIR MOUSE — Ultra-Low-Latency Gyro + 360° Joystick + Live Screen Keyboard
   + Drag-and-Drop Edit Layout Mode + Zero-Lag GPU One-Hand Mode
   ========================================================================== */

(() => {
  "use strict";

  const OP_MOVE = 0x01;
  const OP_SCROLL = 0x03;

  const moveBuf = new ArrayBuffer(10);
  const moveView = new DataView(moveBuf);
  const scrollBuf = new ArrayBuffer(5);
  const scrollView = new DataView(scrollBuf);

  const isIOS = /iPhone|iPad|iPod/i.test(navigator.userAgent) ||
    (navigator.platform === "MacIntel" && navigator.maxTouchPoints > 1);
  const isAndroid = /Android/i.test(navigator.userAgent);
  document.documentElement.dataset.platform = isIOS ? "ios" : (isAndroid ? "android" : "other");

  // ---------- Block Browser Double-Tap / Triple-Tap / Pinch Zoom / Android Context Menu ----------
  window.addEventListener("contextmenu", (e) => {
    if (!e.target.closest("input, textarea")) e.preventDefault();
  });
  document.addEventListener("gesturestart", (e) => e.preventDefault(), { passive: false });
  document.addEventListener("gesturechange", (e) => e.preventDefault(), { passive: false });
  document.addEventListener("gestureend", (e) => e.preventDefault(), { passive: false });
  document.addEventListener("dblclick", (e) => {
    if (!e.target.closest("input, textarea")) e.preventDefault();
  }, { passive: false });
  let _lastTouchEnd = 0;
  document.addEventListener("touchend", (e) => {
    // Allow smooth scrolling, input editing, and sheet buttons inside Settings/Pen sheets
    if (e.target.closest("input, textarea, .sheet-backdrop")) return;
    const now = performance.now();
    if (now - _lastTouchEnd < 360) e.preventDefault();
    _lastTouchEnd = now;
  }, { passive: false });

  // ---------- Cookie + LocalStorage Dual Persistence ----------
  function getCookie(name) {
    const m = document.cookie.match(new RegExp("(?:^|; )" + name + "=([^;]*)"));
    return m ? decodeURIComponent(m[1]) : null;
  }
  function setCookie(name, val) {
    try {
      document.cookie = `${name}=${encodeURIComponent(val)}; max-age=31536000; path=/; SameSite=Lax`;
    } catch (_) {}
  }
  function readPref(key, fallback) {
    const ls = localStorage.getItem(key);
    if (ls !== null) return ls;
    const ck = getCookie(key);
    if (ck !== null) return ck;
    return fallback;
  }
  function writePref(key, val) {
    const s = String(val);
    try { localStorage.setItem(key, s); } catch (_) {}
    setCookie(key, s);
  }

  function detectDeviceModel() {
    const ua = navigator.userAgent || "";
    if (/iPhone/i.test(ua)) return "iPhone";
    if (/iPad/i.test(ua)) return "iPad";
    const m = ua.match(/Android[^;]*;\s*([^)]+)\)/i);
    if (m && m[1]) {
      const cleaned = m[1].replace(/Build\/.*$/i, "").trim();
      if (cleaned) return cleaned.slice(0, 26);
    }
    if (/Android/i.test(ua)) return "Android";
    return "Mobile Web";
  }

  function getOrCreateDeviceId() {
    let id = readPref("airmouse_device_id", "");
    if (!id) {
      id = "dev_" + Math.random().toString(36).slice(2, 10) + Date.now().toString(36).slice(-4);
      writePref("airmouse_device_id", id);
    }
    return id;
  }

  function getDeviceFingerprint() {
    const model = detectDeviceModel().toLowerCase().replace(/[^a-z0-9]+/g, "_");
    const sw = Math.min(screen.width || 0, screen.height || 0);
    const sh = Math.max(screen.width || 0, screen.height || 0);
    return `fp_${model}_${sw}x${sh}`;
  }

  const URL_TOKEN = new URLSearchParams(location.search).get("token") || "";

  const DEFAULT_LAYOUT = {
    sections: ["grid", "joystick", "extras"],
    tiles: ["pen", "erase", "undo", "click"],
    extras: ["recenter", "slides"],
  };

  function loadSavedLayout() {
    try {
      const raw = localStorage.getItem("airmouse_layout_v1");
      if (!raw) return JSON.parse(JSON.stringify(DEFAULT_LAYOUT));
      const parsed = JSON.parse(raw);
      return {
        sections: Array.isArray(parsed.sections) && parsed.sections.length === 3 ? parsed.sections : [...DEFAULT_LAYOUT.sections],
        tiles: Array.isArray(parsed.tiles) && parsed.tiles.length === 4 ? parsed.tiles : [...DEFAULT_LAYOUT.tiles],
        extras: Array.isArray(parsed.extras) && parsed.extras.length === 2 ? parsed.extras : [...DEFAULT_LAYOUT.extras],
      };
    } catch (_) {
      return JSON.parse(JSON.stringify(DEFAULT_LAYOUT));
    }
  }

  // ---------- App State ----------
  const state = {
    ws: null,
    connected: false,
    approved: false,
    deviceNumber: null,
    serverStopped: false,
    kicked: false,
    deviceId: getOrCreateDeviceId(),
    fingerprint: getDeviceFingerprint(),
    deviceName: readPref("airmouse_device_name", detectDeviceModel()),
    allowClicking: false,
    theme: readPref("airmouse_theme", "nothing"),

    gyroActive: false,
    gyroPermissionGranted: false,
    gyroMode: readPref("airmouse_gyromode", "auto"), // "auto" | "android" | "ios"
    calibrating: false,
    calSamples: [],
    biasWx: parseFloat(readPref("airmouse_bias_x", "0")) || 0,
    biasWy: parseFloat(readPref("airmouse_bias_y", "0")) || 0,
    biasWz: parseFloat(readPref("airmouse_bias_z", "0")) || 0,
    autoBiasWx: parseFloat(readPref("airmouse_bias_x", "0")) || 0,
    autoBiasWy: parseFloat(readPref("airmouse_bias_y", "0")) || 0,
    autoBiasWz: parseFloat(readPref("airmouse_bias_z", "0")) || 0,
    stillSinceTs: 0,
    isStationary: false,
    sensitivity: parseFloat(readPref("airmouse_sens", "1.0")),
    invertX: readPref("airmouse_invx", "0") === "1",
    invertY: readPref("airmouse_invy", "0") === "1",
    swapXY: readPref("airmouse_swapxy", "0") === "1",
    lastMotionTime: 0,
    lastOrientAlpha: null,
    lastOrientBeta: null,
    receivedRotationRate: false,
    scrollHolding: false,
    scrollAccumY: 0,
    scrollAccumX: 0,
    // Live gravity tilt angles (deg) for angle-locked continuous tilt-to-scroll!
    curPitchDeg: 0,
    curRollDeg: 0,
    hasGravityAngle: false,
    scrollBasePitch: 0,
    scrollBaseRoll: 0,
    scrollTouchVelX: 0,
    scrollTouchVelY: 0,
    pendingDx: 0,
    pendingDy: 0,

    penTool: readPref("airmouse_tool", "pen"),
    prevPenTool: readPref("airmouse_prevtool", readPref("airmouse_tool", "pen") === "laser" ? "pen" : "laser"),
    penColor: readPref("airmouse_color", "#FF2A2A"),
    penWidth: parseInt(readPref("airmouse_width", "5"), 10) || 5,
    spotEraserActive: false,
    triggerPressed: false,
    joyActive: false,
    padCenterLocked: false,
    joyDrawOnPress: readPref("airmouse_joydraw", "1") !== "0",
    joyNx: 0,
    joyNy: 0,
    backdrop: "transparent",

    kbdOpen: false,
    kbdMoving: false,
    kbdFontSize: parseInt(readPref("airmouse_kbdsize", "36"), 10) || 36,
    kbdDirty: false,
    cursorMovedSinceTextAnchor: false,
    padLastMoveTs: 0,
    emaYaw: 0,
    emaPitch: 0,
    emaPadDx: 0,
    emaPadDy: 0,

    editMode: false,
    layout: loadSavedLayout(),

    autoFullscreen: readPref("airmouse_autofs", "1") !== "0",
    autoFsAttempted: false,

    oneHand: readPref("airmouse_onehand", "0") === "1",
    oneHandSide: readPref("airmouse_ohside", "right"),
    oneHandTopRatio: parseFloat(readPref("airmouse_ohtop", "0.22")),
    ohX: 10,
    ohY: 120,
  };

  // ---------- DOM References ----------
  const el = {
    html: document.documentElement,
    appShell: document.getElementById("appShell"),
    ohGrip: document.getElementById("ohGrip"),
    ohSnapLeft: document.getElementById("ohSnapLeft"),
    ohSnapRight: document.getElementById("ohSnapRight"),
    ohExitBtn: document.getElementById("ohExitBtn"),

    connDot: document.getElementById("connDot"),
    connLabel: document.getElementById("connLabel"),
    deviceNumBadge: document.getElementById("deviceNumBadge"),
    approvalGate: document.getElementById("approvalGate"),
    gateDeviceNum: document.getElementById("gateDeviceNum"),
    gateTitle: document.getElementById("gateTitle"),
    gateDesc: document.getElementById("gateDesc"),
    gateStatusPill: document.getElementById("gateStatusPill"),
    gateReconnectBtn: document.getElementById("gateReconnectBtn"),
    gyroToggleBtn: document.getElementById("gyroToggleBtn"),
    gyroBtnText: document.getElementById("gyroBtnText"),
    gyroBanner: document.getElementById("gyroBanner"),
    allowClickTopBtn: document.getElementById("allowClickTopBtn"),
    allowClickTopText: document.getElementById("allowClickTopText"),
    approvalBanner: document.getElementById("approvalBanner"),
    approvalBannerText: document.getElementById("approvalBannerText"),
    calibrateTopBtn: document.getElementById("calibrateTopBtn"),
    oneHandBtn: document.getElementById("oneHandBtn"),
    fullscreenBtn: document.getElementById("fullscreenBtn"),
    keyboardBtn: document.getElementById("keyboardBtn"),
    editLayoutBtn: document.getElementById("editLayoutBtn"),
    settingsBtn: document.getElementById("settingsBtn"),

    resetLayoutBtn: document.getElementById("resetLayoutBtn"),
    doneEditBtn: document.getElementById("doneEditBtn"),

    kbdPanel: document.getElementById("kbdPanel"),
    kbdMoveBtn: document.getElementById("kbdMoveBtn"),
    kbdInput: document.getElementById("kbdInput"),
    kbdSizes: document.getElementById("kbdSizes"),
    kbdDoneBtn: document.getElementById("kbdDoneBtn"),
    kbdUndoBtn: document.getElementById("kbdUndoBtn"),

    sectionsContainer: document.getElementById("sectionsContainer"),
    gridControls: document.getElementById("gridControls"),
    extraBar: document.getElementById("extraBar"),

    btnPen: document.getElementById("btnPen"),
    penColorChip: document.getElementById("penColorChip"),
    penLabel: document.getElementById("penLabel"),
    penSub: document.getElementById("penSub"),

    btnErase: document.getElementById("btnErase"),
    eraseBadge: document.getElementById("eraseBadge"),
    eraseLabel: document.getElementById("eraseLabel"),

    btnUndo: document.getElementById("btnUndo"),
    redoTrigger: document.getElementById("redoTrigger"),
    btnClick: document.getElementById("btnClick"),

    btnDrawTrigger: document.getElementById("btnDrawTrigger"),
    joyArena: document.getElementById("joyArena"),
    joyKnob: document.getElementById("joyKnob"),
    joyModePill: document.getElementById("joyModePill"),
    triggerDot: document.getElementById("triggerDot"),
    triggerTitle: document.getElementById("triggerTitle"),
    triggerSub: document.getElementById("triggerSub"),
    triggerToolPill: document.getElementById("triggerToolPill"),

    btnExtra1: document.getElementById("btnExtra1"),
    recenterIcon: document.getElementById("recenterIcon"),
    recenterWord: document.getElementById("recenterWord"),
    recenterSlash: document.getElementById("recenterSlash"),
    scrollWord: document.getElementById("scrollWord"),
    recenterSub: document.getElementById("recenterSub"),
    btnExtra2: document.getElementById("btnExtra2"),

    penSheetBackdrop: document.getElementById("penSheetBackdrop"),
    closePenSheet: document.getElementById("closePenSheet"),
    toolGrid: document.getElementById("toolGrid"),
    colorRow: document.getElementById("colorRow"),
    widthSlider: document.getElementById("widthSlider"),
    widthVal: document.getElementById("widthVal"),

    settingsBackdrop: document.getElementById("settingsBackdrop"),
    closeSettingsSheet: document.getElementById("closeSettingsSheet"),
    closeSettingsBottomBtn: document.getElementById("closeSettingsBottomBtn"),
    sensSlider: document.getElementById("sensSlider"),
    sensVal: document.getElementById("sensVal"),
    settingsCalibrateBtn: document.getElementById("settingsCalibrateBtn"),
    invertXBtn: document.getElementById("invertXBtn"),
    invertYBtn: document.getElementById("invertYBtn"),
    swapXYBtn: document.getElementById("swapXYBtn"),
    settingsOneHandBtn: document.getElementById("settingsOneHandBtn"),
    settingsAllowClickBtn: document.getElementById("settingsAllowClickBtn"),
    phoneNameInput: document.getElementById("phoneNameInput"),
    saveSettingsBtn: document.getElementById("saveSettingsBtn"),
    autoFsBtn: document.getElementById("autoFsBtn"),
    settingsFsNowBtn: document.getElementById("settingsFsNowBtn"),
    quitClientBtn: document.getElementById("quitClientBtn"),

    toast: document.getElementById("toast"),
    iosHapticLabel: document.getElementById("iosHapticLabel"),

    calWizard: document.getElementById("calWizard"),
    calStepDots: document.getElementById("calStepDots"),
    calStage: document.getElementById("calStage"),
    calArrow: document.getElementById("calArrow"),
    calTitle: document.getElementById("calTitle"),
    calDesc: document.getElementById("calDesc"),
    calBarFill: document.getElementById("calBarFill"),
    calActionBtn: document.getElementById("calActionBtn"),
  };

  // ---------- Helpers + Whole-UI iPhone Taptic Engine & Android Haptics ----------
  let toastTimer = null;
  function showToast(msg) {
    el.toast.textContent = msg;
    el.toast.classList.add("show");
    clearTimeout(toastTimer);
    toastTimer = setTimeout(() => el.toast.classList.remove("show"), 1550);
  }

  let _lastHapticTs = 0;
  function haptic(ms = 12, force = false) {
    const now = performance.now();
    if (!force && now - _lastHapticTs < 28) return;
    _lastHapticTs = now;
    try {
      if (isIOS && el.iosHapticLabel) {
        // Real iPhone Taptic Engine pulse via Safari 17.4+ native checkbox switch
        el.iosHapticLabel.click();
        return;
      }
      if (navigator.vibrate) {
        navigator.vibrate(ms);
      }
    } catch (_) {}
  }

  // Whole-UI automatic tactile haptic on every button tap/slider interaction
  document.addEventListener("pointerdown", (e) => {
    if (e.target.closest("button, .swatch, .tool-chip, .seg-btn, .pill-btn, .tool-pill-btn, .oh-mini-btn, .kbd-sz, .eb-btn, .sec-move-btn")) {
      haptic(10);
    }
  }, { passive: true });

  function detectDeviceName() {
    return state.deviceName || detectDeviceModel();
  }

  function exportProfileObject() {
    return {
      deviceName: state.deviceName,
      theme: state.theme,
      gyroMode: state.gyroMode,
      biasWx: state.biasWx,
      biasWy: state.biasWy,
      biasWz: state.biasWz,
      sensitivity: state.sensitivity,
      invertX: state.invertX,
      invertY: state.invertY,
      swapXY: state.swapXY,
      penTool: state.penTool,
      prevPenTool: state.prevPenTool,
      penColor: state.penColor,
      penWidth: state.penWidth,
      kbdFontSize: state.kbdFontSize,
      joyDrawOnPress: state.joyDrawOnPress,
      autoFullscreen: state.autoFullscreen,
      oneHand: state.oneHand,
      oneHandSide: state.oneHandSide,
      oneHandTopRatio: state.oneHandTopRatio,
      layout: state.layout,
    };
  }

  function persistLocalProfile() {
    writePref("airmouse_device_name", state.deviceName);
    writePref("airmouse_theme", state.theme);
    writePref("airmouse_gyromode", state.gyroMode);
    writePref("airmouse_bias_x", state.biasWx.toFixed(4));
    writePref("airmouse_bias_y", state.biasWy.toFixed(4));
    writePref("airmouse_bias_z", state.biasWz.toFixed(4));
    writePref("airmouse_sens", state.sensitivity);
    writePref("airmouse_invx", state.invertX ? "1" : "0");
    writePref("airmouse_invy", state.invertY ? "1" : "0");
    writePref("airmouse_swapxy", state.swapXY ? "1" : "0");
    writePref("airmouse_tool", state.penTool);
    writePref("airmouse_prevtool", state.prevPenTool);
    writePref("airmouse_color", state.penColor);
    writePref("airmouse_width", state.penWidth);
    writePref("airmouse_kbdsize", state.kbdFontSize);
    writePref("airmouse_joydraw", state.joyDrawOnPress ? "1" : "0");
    writePref("airmouse_autofs", state.autoFullscreen ? "1" : "0");
    writePref("airmouse_onehand", state.oneHand ? "1" : "0");
    writePref("airmouse_ohside", state.oneHandSide);
    writePref("airmouse_ohtop", state.oneHandTopRatio.toFixed(3));
    try { localStorage.setItem("airmouse_layout_v1", JSON.stringify(state.layout)); } catch (_) {}
  }

  let _autoSaveTimer = null;
  function scheduleSaveProfileToServer(immediate = false) {
    persistLocalProfile();
    clearTimeout(_autoSaveTimer);
    if (immediate) {
      if (state.connected && state.approved) {
        sendJson({ type: "save_profile", profile: exportProfileObject() });
      }
      return;
    }
    _autoSaveTimer = setTimeout(() => {
      if (state.connected && state.approved) {
        sendJson({ type: "save_profile", profile: exportProfileObject() });
      }
    }, 350);
  }

  function applyIncomingProfile(p) {
    if (!p || typeof p !== "object") return;
    if (typeof p.deviceName === "string" && p.deviceName.trim()) state.deviceName = p.deviceName.trim().slice(0, 28);
    if (typeof p.theme === "string") applyTheme(p.theme);
    if (typeof p.gyroMode === "string" && ["auto", "android", "ios"].includes(p.gyroMode)) state.gyroMode = p.gyroMode;
    if (typeof p.biasWx === "number") { state.biasWx = p.biasWx; state.autoBiasWx = p.biasWx; }
    if (typeof p.biasWy === "number") { state.biasWy = p.biasWy; state.autoBiasWy = p.biasWy; }
    if (typeof p.biasWz === "number") { state.biasWz = p.biasWz; state.autoBiasWz = p.biasWz; }
    if (typeof p.sensitivity === "number") state.sensitivity = p.sensitivity;
    if (typeof p.invertX === "boolean") state.invertX = p.invertX;
    if (typeof p.invertY === "boolean") state.invertY = p.invertY;
    if (typeof p.swapXY === "boolean") state.swapXY = p.swapXY;
    if (typeof p.penTool === "string") state.penTool = p.penTool;
    if (typeof p.prevPenTool === "string" && p.prevPenTool !== state.penTool) state.prevPenTool = p.prevPenTool;
    if (typeof p.penColor === "string") state.penColor = p.penColor;
    if (typeof p.penWidth === "number") state.penWidth = p.penWidth;
    if (typeof p.kbdFontSize === "number") state.kbdFontSize = p.kbdFontSize;
    if (typeof p.joyDrawOnPress === "boolean") state.joyDrawOnPress = p.joyDrawOnPress;
    if (typeof p.autoFullscreen === "boolean") state.autoFullscreen = p.autoFullscreen;
    if (p.layout && Array.isArray(p.layout.sections) && Array.isArray(p.layout.tiles) && Array.isArray(p.layout.extras)) {
      state.layout = p.layout;
      applyLayoutFromState();
    }
    if (typeof p.oneHandSide === "string") state.oneHandSide = p.oneHandSide;
    if (typeof p.oneHandTopRatio === "number") state.oneHandTopRatio = p.oneHandTopRatio;
    if (typeof p.oneHand === "boolean") applyOneHandMode(p.oneHand, false);
    persistLocalProfile();
    syncSettingsUI();
    updateFullscreenUI();
    updateToolUI();
    showToast(`LOADED ${state.deviceName.toUpperCase()} PROFILE`);
  }

  function updateAllowClickingUI() {
    el.allowClickTopBtn.classList.toggle("active", state.allowClicking);
    el.allowClickTopText.textContent = state.allowClicking ? "CLICK ON" : "CLICK OFF";
    el.settingsAllowClickBtn.classList.toggle("active", state.allowClicking);
    el.settingsAllowClickBtn.textContent = state.allowClicking
      ? "ALLOW CLICKING APPS: ON (PC MOUSE ACTIVE)"
      : "ALLOW CLICKING APPS: OFF (WHITEBOARD ONLY)";
  }

  function toggleAllowClicking() {
    haptic(14);
    state.allowClicking = !state.allowClicking;
    updateAllowClickingUI();
    sendJson({ type: "set_allow_clicking", enabled: state.allowClicking });
    showToast(state.allowClicking ? "CLICKING ON (PC MOUSE)" : "WHITEBOARD ONLY (CLICKING OFF)");
  }

  el.allowClickTopBtn.addEventListener("click", toggleAllowClicking);
  el.settingsAllowClickBtn.addEventListener("click", toggleAllowClicking);

  el.saveSettingsBtn.addEventListener("click", () => {
    haptic(16);
    const nameVal = el.phoneNameInput.value.trim();
    if (nameVal) state.deviceName = nameVal.slice(0, 28);
    scheduleSaveProfileToServer(true);
    showToast("SETTINGS SAVED FOR THIS PHONE ✓");
  });

  // ---------- Theme ----------
  function applyTheme(theme) {
    state.theme = theme === "iphone" ? "iphone" : "nothing";
    el.html.setAttribute("data-theme", state.theme);
    localStorage.setItem("airmouse_theme", state.theme);
    document.querySelectorAll("[data-set-theme]").forEach((b) => {
      b.classList.toggle("active", b.dataset.setTheme === state.theme);
    });
  }

  document.querySelectorAll("[data-set-theme]").forEach((b) => {
    b.addEventListener("click", () => {
      haptic(10);
      applyTheme(b.dataset.setTheme);
      scheduleSaveProfileToServer();
    });
  });

  // ---------- CUSTOMIZABLE EDIT LAYOUT MODE ----------
  function saveLayout() {
    localStorage.setItem("airmouse_layout_v1", JSON.stringify(state.layout));
    scheduleSaveProfileToServer();
  }

  function applyLayoutFromState() {
    // Reorder sections
    for (const secKey of state.layout.sections) {
      const node = el.sectionsContainer.querySelector(`[data-section="${secKey}"]`);
      if (node) el.sectionsContainer.appendChild(node);
    }
    // Reorder 2x2 grid tiles
    for (const tileKey of state.layout.tiles) {
      const node = el.gridControls.querySelector(`[data-tile="${tileKey}"]`);
      if (node) el.gridControls.appendChild(node);
    }
    // Reorder extra buttons
    for (const extKey of state.layout.extras) {
      const node = el.extraBar.querySelector(`[data-extra="${extKey}"]`);
      if (node) el.extraBar.appendChild(node);
    }
  }

  function setEditMode(enabled) {
    state.editMode = !!enabled;
    el.appShell.classList.toggle("edit-mode", state.editMode);
    el.editLayoutBtn.classList.toggle("active", state.editMode);
    if (state.editMode) {
      if (state.kbdOpen) closeKeyboardPanel(true);
      showToast("EDIT MODE · DRAG TILES OR MOVE SECTIONS");
    } else {
      saveLayout();
      showToast("LAYOUT SAVED");
    }
  }

  el.editLayoutBtn.addEventListener("click", () => {
    haptic(12);
    setEditMode(!state.editMode);
  });
  el.doneEditBtn.addEventListener("click", () => {
    haptic(12);
    setEditMode(false);
  });
  el.resetLayoutBtn.addEventListener("click", () => {
    haptic(14);
    state.layout = JSON.parse(JSON.stringify(DEFAULT_LAYOUT));
    applyLayoutFromState();
    saveLayout();
    showToast("LAYOUT RESET TO DEFAULT");
  });

  // Section Up / Down arrows in Edit Mode
  el.sectionsContainer.querySelectorAll(".sec-move-btn").forEach((btn) => {
    btn.addEventListener("click", (e) => {
      e.stopPropagation();
      const secEl = btn.closest(".layout-section");
      if (!secEl) return;
      const key = secEl.dataset.section;
      const idx = state.layout.sections.indexOf(key);
      if (idx < 0) return;
      const dir = btn.dataset.dir === "up" ? -1 : 1;
      const target = idx + dir;
      if (target < 0 || target >= state.layout.sections.length) return;
      [state.layout.sections[idx], state.layout.sections[target]] = [state.layout.sections[target], state.layout.sections[idx]];
      applyLayoutFromState();
      saveLayout();
      haptic(10);
    });
  });

  // Pointer Drag-and-Drop swapping for 2x2 tiles & Extra buttons in Edit Mode
  function setupContainerTileSwap(container, attrName, listKey) {
    let dragEl = null;
    let dragPointer = null;
    let overEl = null;

    container.addEventListener("pointerdown", (e) => {
      if (!state.editMode) return;
      const item = e.target.closest(`[${attrName}]`);
      if (!item) return;
      e.preventDefault();
      e.stopPropagation();
      dragEl = item;
      dragPointer = e.pointerId;
      try { container.setPointerCapture(e.pointerId); } catch (_) {}
      dragEl.classList.add("dragging-tile");
      haptic(12);
    }, true);

    container.addEventListener("pointermove", (e) => {
      if (!dragEl || e.pointerId !== dragPointer) return;
      e.preventDefault();
      const hit = document.elementFromPoint(e.clientX, e.clientY);
      const target = hit ? hit.closest(`[${attrName}]`) : null;
      if (overEl && overEl !== target) overEl.classList.remove("drop-target");
      if (target && target !== dragEl && container.contains(target)) {
        overEl = target;
        overEl.classList.add("drop-target");
      } else {
        overEl = null;
      }
    }, true);

    const endSwap = (e) => {
      if (!dragEl || e.pointerId !== dragPointer) return;
      dragEl.classList.remove("dragging-tile");
      if (overEl) {
        overEl.classList.remove("drop-target");
        const k1 = dragEl.getAttribute(attrName);
        const k2 = overEl.getAttribute(attrName);
        const arr = state.layout[listKey];
        const i1 = arr.indexOf(k1);
        const i2 = arr.indexOf(k2);
        if (i1 >= 0 && i2 >= 0 && i1 !== i2) {
          [arr[i1], arr[i2]] = [arr[i2], arr[i1]];
          applyLayoutFromState();
          saveLayout();
          haptic(16);
        }
      }
      dragEl = null;
      overEl = null;
      dragPointer = null;
    };

    container.addEventListener("pointerup", endSwap, true);
    container.addEventListener("pointercancel", endSwap, true);
  }

  setupContainerTileSwap(el.gridControls, "data-tile", "tiles");
  setupContainerTileSwap(el.extraBar, "data-extra", "extras");

  // ---------- GPU-ACCELERATED ZERO-LAG ONE-HAND MODE ----------
  function setOneHandTransform(x, y, animate) {
    state.ohX = x;
    state.ohY = y;
    el.appShell.classList.toggle("snapping", !!animate);
    el.appShell.style.transform = `translate3d(${Math.round(x)}px, ${Math.round(y)}px, 0)`;
  }

  function positionOneHandShell(animate = true) {
    if (!state.oneHand) {
      el.appShell.style.width = "";
      el.appShell.style.transform = "";
      el.appShell.classList.remove("snapping");
      return;
    }
    const vw = window.innerWidth;
    const vh = window.innerHeight;
    const w = Math.min(vw - 18, Math.max(252, Math.min(312, Math.round(vw * 0.76))));
    el.appShell.style.width = `${w}px`;

    const h = el.appShell.offsetHeight || Math.round(vh * 0.68);
    const padX = 10;
    const maxTop = Math.max(12, vh - h - 14);
    const topPx = Math.max(12, Math.min(maxTop, Math.round(state.oneHandTopRatio * vh)));
    const leftPx = state.oneHandSide === "left" ? padX : Math.max(padX, vw - w - padX);
    setOneHandTransform(leftPx, topPx, animate);
  }

  function applyOneHandMode(enabled, announce = false) {
    state.oneHand = !!enabled;
    localStorage.setItem("airmouse_onehand", state.oneHand ? "1" : "0");
    el.appShell.classList.toggle("one-hand", state.oneHand);
    el.oneHandBtn.classList.toggle("active", state.oneHand);
    el.settingsOneHandBtn.textContent = `1-HAND: ${state.oneHand ? "ON" : "OFF"}`;
    el.settingsOneHandBtn.classList.toggle("active", state.oneHand);
    positionOneHandShell(true);
    if (announce) showToast(state.oneHand ? `ONE-HAND (${state.oneHandSide.toUpperCase()})` : "FULL SCREEN");
  }

  el.oneHandBtn.addEventListener("click", () => { haptic(12); applyOneHandMode(!state.oneHand, true); scheduleSaveProfileToServer(); });
  el.settingsOneHandBtn.addEventListener("click", () => { haptic(12); applyOneHandMode(!state.oneHand, true); scheduleSaveProfileToServer(); });
  el.ohExitBtn.addEventListener("click", () => { haptic(12); applyOneHandMode(false, true); scheduleSaveProfileToServer(); });
  el.ohSnapLeft.addEventListener("click", () => {
    haptic(10);
    state.oneHandSide = "left";
    localStorage.setItem("airmouse_ohside", "left");
    positionOneHandShell(true);
    scheduleSaveProfileToServer();
  });
  el.ohSnapRight.addEventListener("click", () => {
    haptic(10);
    state.oneHandSide = "right";
    localStorage.setItem("airmouse_ohside", "right");
    positionOneHandShell(true);
    scheduleSaveProfileToServer();
  });

  // Pure transform GPU dragging (zero layout reflow -> buttery smooth!)
  let ohDragging = false, ohDragPointer = null;
  let ohStartX = 0, ohStartY = 0, ohOrigX = 0, ohOrigY = 0, ohW = 280, ohH = 440;

  el.ohGrip.addEventListener("pointerdown", (e) => {
    if (!state.oneHand) return;
    e.preventDefault();
    ohDragging = true;
    ohDragPointer = e.pointerId;
    try { el.ohGrip.setPointerCapture(e.pointerId); } catch (_) {}
    el.appShell.classList.remove("snapping");
    ohStartX = e.clientX;
    ohStartY = e.clientY;
    ohOrigX = state.ohX;
    ohOrigY = state.ohY;
    ohW = el.appShell.offsetWidth;
    ohH = el.appShell.offsetHeight;
  });

  el.ohGrip.addEventListener("pointermove", (e) => {
    if (!ohDragging || e.pointerId !== ohDragPointer) return;
    e.preventDefault();
    const nx = Math.max(6, Math.min(window.innerWidth - ohW - 6, ohOrigX + (e.clientX - ohStartX)));
    const ny = Math.max(10, Math.min(window.innerHeight - ohH - 10, ohOrigY + (e.clientY - ohStartY)));
    setOneHandTransform(nx, ny, false);
  });

  const endOhDrag = (e) => {
    if (!ohDragging || e.pointerId !== ohDragPointer) return;
    ohDragging = false;
    ohDragPointer = null;
    const vw = window.innerWidth;
    const vh = window.innerHeight;
    state.oneHandSide = (state.ohX + ohW * 0.5) < vw * 0.5 ? "left" : "right";
    state.oneHandTopRatio = Math.max(0.02, Math.min(0.6, state.ohY / Math.max(1, vh)));
    localStorage.setItem("airmouse_ohside", state.oneHandSide);
    localStorage.setItem("airmouse_ohtop", state.oneHandTopRatio.toFixed(3));
    positionOneHandShell(true);
    haptic(10);
  };
  el.ohGrip.addEventListener("pointerup", endOhDrag);
  el.ohGrip.addEventListener("pointercancel", endOhDrag);

  window.addEventListener("resize", () => { if (state.oneHand) positionOneHandShell(false); });

  // ---------- FULLSCREEN MODE (Auto-Enter on First Touch + 1-Tap Toggle) ----------
  function isFullscreenNow() {
    return !!(document.fullscreenElement || document.webkitFullscreenElement);
  }

  function updateFullscreenUI() {
    const active = isFullscreenNow();
    el.fullscreenBtn.classList.toggle("active", active);
    el.settingsFsNowBtn.textContent = active ? "EXIT FULLSCREEN" : "ENTER FULLSCREEN ⛶";
    el.autoFsBtn.textContent = `AUTO FULLSCREEN: ${state.autoFullscreen ? "ON" : "OFF"}`;
    el.autoFsBtn.classList.toggle("active", state.autoFullscreen);
  }

  async function enterFullscreen(showFeedback = false) {
    const docEl = document.documentElement;
    const req = docEl.requestFullscreen || docEl.webkitRequestFullscreen;
    if (typeof req === "function") {
      try {
        await req.call(docEl, { navigationUI: "hide" });
        updateFullscreenUI();
        if (showFeedback) showToast("FULLSCREEN ON");
        return true;
      } catch (_) {
        try {
          await req.call(docEl);
          updateFullscreenUI();
          if (showFeedback) showToast("FULLSCREEN ON");
          return true;
        } catch (__) {}
      }
    }
    // iPhone Safari fallback: minimize toolbar & guide Add to Home Screen for bar-free PWA
    try { window.scrollTo(0, 1); } catch (_) {}
    if (showFeedback) {
      showToast(isIOS ? "iPHONE: SHARE ↑ → ADD TO HOME SCREEN" : "FULLSCREEN UNAVAILABLE");
    }
    return false;
  }

  async function toggleFullscreen() {
    haptic(12);
    if (isFullscreenNow()) {
      const exitFn = document.exitFullscreen || document.webkitExitFullscreen;
      if (exitFn) { try { await exitFn.call(document); } catch (_) {} }
      updateFullscreenUI();
      showToast("FULLSCREEN OFF");
    } else {
      await enterFullscreen(true);
    }
  }

  el.fullscreenBtn.addEventListener("click", toggleFullscreen);
  el.settingsFsNowBtn.addEventListener("click", toggleFullscreen);
  el.autoFsBtn.addEventListener("click", () => {
    haptic(10);
    state.autoFullscreen = !state.autoFullscreen;
    localStorage.setItem("airmouse_autofs", state.autoFullscreen ? "1" : "0");
    updateFullscreenUI();
  });
  document.addEventListener("fullscreenchange", updateFullscreenUI);
  document.addEventListener("webkitfullscreenchange", updateFullscreenUI);

  // Auto-enter fullscreen silently on the very first user tap anywhere (browser gesture requirement)
  function onFirstGestureForFullscreen() {
    if (state.autoFsAttempted) return;
    state.autoFsAttempted = true;
    if (state.autoFullscreen && !isFullscreenNow()) {
      enterFullscreen(false);
    }
  }
  document.addEventListener("pointerdown", onFirstGestureForFullscreen, { passive: true, once: true });

  // ---------- LIVE SCREEN KEYBOARD + MOVE TEXT BEFORE PLACING ----------
  function setKbdMoving(moving) {
    state.kbdMoving = !!moving && state.kbdOpen;
    el.kbdMoveBtn.classList.toggle("active", state.kbdMoving);
    el.kbdMoveBtn.textContent = state.kbdMoving ? "✥ MOVING..." : "✥ MOVE TEXT";
    el.btnDrawTrigger.classList.toggle("moving-text", state.kbdMoving);
    if (state.kbdMoving) {
      el.kbdInput.blur(); // Hide phone keyboard so the big Draw Pad is clear to drag text!
    }
    sendJson({ type: "text_move_mode", moving: state.kbdMoving });
    updateToolUI();
  }

  function openKeyboardPanel() {
    if (state.editMode) setEditMode(false);
    state.kbdOpen = true;
    state.kbdMoving = false;
    state.kbdDirty = false;
    state.cursorMovedSinceTextAnchor = false;
    el.kbdPanel.classList.add("open");
    el.keyboardBtn.classList.add("active");
    el.kbdMoveBtn.classList.remove("active");
    el.kbdMoveBtn.textContent = "✥ MOVE TEXT";
    el.btnDrawTrigger.classList.remove("moving-text");
    el.kbdInput.value = "";
    sendJson({ type: "text_begin", color: state.penColor, fontSize: state.kbdFontSize });
    setTimeout(() => el.kbdInput.focus(), 40);
    showToast("TYPE TEXT · TAP ✥ MOVE TO POSITION");
  }

  function closeKeyboardPanel(commit = true) {
    if (!state.kbdOpen) return;
    if (state.kbdMoving) setKbdMoving(false);
    state.kbdOpen = false;
    el.kbdPanel.classList.remove("open");
    el.keyboardBtn.classList.remove("active");
    el.kbdInput.blur();
    if (commit) sendJson({ type: "text_commit" });
    else sendJson({ type: "text_cancel" });
    el.kbdInput.value = "";
    state.kbdDirty = false;
    updateToolUI();
  }

  el.kbdMoveBtn.addEventListener("click", () => {
    haptic(14, true);
    if (!state.kbdOpen) return;
    setKbdMoving(!state.kbdMoving);
    showToast(state.kbdMoving ? "DRAG PAD OR MOVE PHONE TO PLACE TEXT" : "RESUME TYPING");
  });

  el.kbdInput.addEventListener("focus", () => {
    if (state.kbdMoving) setKbdMoving(false);
  });

  el.keyboardBtn.addEventListener("click", () => {
    haptic(12);
    if (state.kbdOpen) closeKeyboardPanel(true);
    else openKeyboardPanel();
  });

  el.kbdDoneBtn.addEventListener("click", () => {
    haptic(12);
    closeKeyboardPanel(true);
    showToast("TEXT PLACED ON SCREEN");
  });

  el.kbdUndoBtn.addEventListener("click", () => {
    haptic(12);
    if (el.kbdInput.value.length > 0) {
      el.kbdInput.value = "";
      sendJson({ type: "text_cancel" });
      sendJson({ type: "text_begin", color: state.penColor, fontSize: state.kbdFontSize });
    } else {
      sendJson({ type: "undo" });
    }
    showToast("UNDO TEXT");
  });

  el.kbdSizes.querySelectorAll(".kbd-sz").forEach((btn) => {
    btn.addEventListener("click", () => {
      haptic(10);
      state.kbdFontSize = parseInt(btn.dataset.size, 10);
      el.kbdSizes.querySelectorAll(".kbd-sz").forEach((b) => b.classList.toggle("active", b === btn));
      sendJson({ type: "text_update", text: el.kbdInput.value, color: state.penColor, fontSize: state.kbdFontSize });
    });
  });

  el.kbdInput.addEventListener("input", () => {
    if (!state.kbdOpen) return;
    // If user moved cursor with joystick/gyro and then started typing fresh, anchor at new cursor spot!
    if (state.cursorMovedSinceTextAnchor) {
      state.cursorMovedSinceTextAnchor = false;
      const freshVal = el.kbdInput.value;
      sendJson({ type: "text_begin", color: state.penColor, fontSize: state.kbdFontSize });
      sendJson({ type: "text_update", text: freshVal, color: state.penColor, fontSize: state.kbdFontSize });
      return;
    }
    state.kbdDirty = el.kbdInput.value.length > 0;
    sendJson({ type: "text_update", text: el.kbdInput.value, color: state.penColor, fontSize: state.kbdFontSize });
  });

  // ---------- WebSocket Bridge ----------
  let reconnectTimer = null;
  let pingTimer = null;

  function sendJson(obj) {
    if (state.ws && state.ws.readyState === WebSocket.OPEN) {
      state.ws.send(JSON.stringify(obj));
    }
  }

  function syncToolConfigToPC() {
    sendJson({ type: "tool_cfg", tool: currentDrawTool(), color: state.penColor, width: state.penWidth });
  }

  function sendBinaryMove(dx, dy) {
    const ws = state.ws;
    if (!ws || ws.readyState !== WebSocket.OPEN || !state.approved) return false;
    if (ws.bufferedAmount > 1024) return false;
    moveView.setUint8(0, OP_MOVE);
    moveView.setFloat32(1, dx, true);
    moveView.setFloat32(5, dy, true);
    moveView.setUint8(9, state.triggerPressed ? 1 : 0);
    ws.send(moveBuf);
    return true;
  }

  function sendBinaryScroll(dy, dx = 0) {
    const ws = state.ws;
    if (!ws || ws.readyState !== WebSocket.OPEN || !state.approved) return;
    if (ws.bufferedAmount > 1024) return;
    scrollView.setUint8(0, OP_SCROLL);
    scrollView.setInt16(1, Math.max(-32767, Math.min(32767, dy | 0)), true);
    scrollView.setInt16(3, Math.max(-32767, Math.min(32767, dx | 0)), true);
    ws.send(scrollBuf);
  }

  function setDeviceNumber(num) {
    if (typeof num === "number" && num > 0) {
      state.deviceNumber = num;
      const tag = `#${num}`;
      el.deviceNumBadge.textContent = tag;
      el.gateDeviceNum.textContent = tag;
    }
  }

  function showLockGate(title, desc, statusText, isDenied = false, showReconnect = false) {
    el.gateTitle.textContent = title;
    el.gateDesc.innerHTML = desc;
    el.gateStatusPill.textContent = statusText;
    el.gateStatusPill.classList.toggle("denied", !!isDenied);
    el.gateReconnectBtn.classList.toggle("show", !!showReconnect);
    el.approvalGate.classList.add("show");
  }

  function hideLockGate() {
    el.gateReconnectBtn.classList.remove("show");
    el.approvalGate.classList.remove("show");
  }

  el.gateReconnectBtn.addEventListener("click", () => {
    haptic(14, true);
    state.kicked = false;
    state.serverStopped = false;
    showLockGate(
      "RECONNECTING...",
      "Click <strong>✓ ACCEPT</strong> under Generate New QR on your laptop to connect again.",
      "⏳ REQUESTING PC APPROVAL",
      false,
      false
    );
    connectWS();
  });

  let lastFrameTime = performance.now();
  let lastAutoScrollHapticTs = 0;
  function flushLoop(now) {
    const dt = Math.min(0.05, Math.max(0.004, (now - lastFrameTime) / 1000));
    lastFrameTime = now;

    if (state.connected && state.approved) {
      // Continuous Angle-Locked Tilt Scroll + Touch-Hold Scroll while holding RECENTER!
      if (state.scrollHolding) {
        let rateY = state.scrollTouchVelY; // wheel units/sec from finger hold-displacement
        let rateX = state.scrollTouchVelX;

        if (state.hasGravityAngle) {
          const dPitch = state.curPitchDeg - state.scrollBasePitch; // + = tilted up/back, - = tilted down/forward
          const dRoll  = state.curRollDeg  - state.scrollBaseRoll;  // + = tilted right, - = tilted left
          const deadP = 5.5; // degrees
          const deadR = 7.0; // degrees

          if (Math.abs(dPitch) > deadP) {
            const magP = Math.min(35, Math.abs(dPitch) - deadP);
            // Smooth gentle-to-brisk auto-scroll curve: slight tilt = slow continuous reading scroll!
            const speedP = (140 + Math.pow(magP / 14.0, 1.45) * 420) * state.sensitivity;
            rateY += Math.sign(dPitch) * speedP;
          }
          if (Math.abs(dRoll) > deadR) {
            const magR = Math.min(35, Math.abs(dRoll) - deadR);
            const speedR = (140 + Math.pow(magR / 14.0, 1.45) * 380) * state.sensitivity;
            rateX += Math.sign(dRoll) * speedR;
          }
        }

        state.scrollAccumY += rateY * dt;
        state.scrollAccumX += rateX * dt;

        let sy = 0, sx = 0;
        if (Math.abs(state.scrollAccumY) >= 24) {
          sy = Math.trunc(state.scrollAccumY);
          state.scrollAccumY -= sy;
        }
        if (Math.abs(state.scrollAccumX) >= 24) {
          sx = Math.trunc(state.scrollAccumX);
          state.scrollAccumX -= sx;
        }
        if (sy !== 0 || sx !== 0) {
          sendBinaryScroll(sy, sx);
          if (now - lastAutoScrollHapticTs > 130) {
            lastAutoScrollHapticTs = now;
            haptic(7, true);
          }
        }
      }

      // Optional smooth rim-glide ONLY when finger has broken free and is pressed at the outer edge (>86%)
      if (state.joyActive && !state.padCenterLocked) {
        const edgeMag = Math.max(Math.abs(state.joyNx), Math.abs(state.joyNy));
        if (edgeMag > 0.86) {
          const push = (edgeMag - 0.86) / 0.14;
          const speed = push * 760 * state.sensitivity;
          const len = Math.hypot(state.joyNx, state.joyNy) || 1;
          state.pendingDx += (state.joyNx / len) * speed * dt;
          state.pendingDy += (state.joyNy / len) * speed * dt;
        }
      }

      if (Math.abs(state.pendingDx) >= 0.08 || Math.abs(state.pendingDy) >= 0.08) {
        if (sendBinaryMove(state.pendingDx, state.pendingDy)) {
          state.pendingDx = 0;
          state.pendingDy = 0;
        }
      }
    }
    requestAnimationFrame(flushLoop);
  }
  requestAnimationFrame(flushLoop);

  function connectWS() {
    if (state.serverStopped || state.kicked) return;
    clearTimeout(reconnectTimer);
    const proto = location.protocol === "https:" ? "wss:" : "ws:";
    const tokParam = URL_TOKEN ? `?token=${encodeURIComponent(URL_TOKEN)}` : "";
    const wsUrl = `${proto}//${location.host}/ws${tokParam}`;

    el.connDot.className = "status-dot";
    el.connLabel.textContent = "CONNECTING...";

    const ws = new WebSocket(wsUrl);
    ws.binaryType = "arraybuffer";
    state.ws = ws;

    ws.onopen = () => {
      state.connected = true;
      state.approved = false;
      el.connDot.className = "status-dot connected";
      el.connLabel.textContent = "VERIFYING...";
      sendJson({
        type: "hello",
        device: detectDeviceName(),
        deviceId: state.deviceId,
        fingerprint: state.fingerprint,
      });
      clearInterval(pingTimer);
      pingTimer = setInterval(() => sendJson({ type: "ping", t: performance.now() }), 2500);
    };

    ws.onmessage = (evt) => {
      if (typeof evt.data !== "string") return;
      try {
        const msg = JSON.parse(evt.data);
        if (msg.type === "welcome") {
          if (typeof msg.allowClicking === "boolean") {
            state.allowClicking = msg.allowClicking;
            updateAllowClickingUI();
          }
        } else if (msg.type === "approved") {
          state.approved = true;
          setDeviceNumber(msg.deviceNumber);
          hideLockGate();
          el.approvalBanner.classList.remove("show");
          if (typeof msg.allowClicking === "boolean") {
            state.allowClicking = msg.allowClicking;
            updateAllowClickingUI();
          }
          el.connLabel.textContent = "CONNECTED";
          syncToolConfigToPC();
          haptic(18, true);
          showToast(`DEVICE #${state.deviceNumber || 1} ALLOWED ✓`);
        } else if (msg.type === "pending_approval") {
          state.approved = false;
          setDeviceNumber(msg.deviceNumber);
          el.connLabel.textContent = "AWAITING ACCEPT";
          showLockGate(
            `DEVICE #${msg.deviceNumber || "-"} LOCKED`,
            "Click <strong>✓ ACCEPT</strong> on the left side under <strong>Generate New QR</strong> on your laptop.",
            "⏳ WAITING FOR PC TO CLICK ACCEPT",
            false,
            false
          );
        } else if (msg.type === "kicked" || msg.type === "denied" || msg.type === "client_quit_ack") {
          state.kicked = true;
          state.approved = false;
          state.connected = false;
          clearInterval(pingTimer);
          clearTimeout(reconnectTimer);
          el.connDot.className = "status-dot error";
          const isSelfQuit = msg.type === "client_quit_ack";
          el.connLabel.textContent = isSelfQuit ? "DISCONNECTED" : (msg.type === "denied" ? "DECLINED BY PC" : "REMOVED BY PC");
          showLockGate(
            isSelfQuit ? "PHONE DISCONNECTED" : (msg.type === "denied" ? "CONNECTION DECLINED" : "REMOVED BY PC"),
            isSelfQuit
              ? "This phone has been forgotten. You can close this browser tab — reconnecting will require clicking <strong>✓ ACCEPT</strong> on your PC."
              : (msg.reason || "Reconnect or scan the QR code and click ACCEPT on your PC."),
            isSelfQuit ? "✓ SAFELY DISCONNECTED" : "✕ ACCESS LOCKED",
            !isSelfQuit,
            true
          );
          haptic(20, true);
        } else if (msg.type === "profile_data" && msg.profile) {
          applyIncomingProfile(msg.profile);
        } else if (msg.type === "profile_saved") {
          // confirmed saved on PC
        } else if (msg.type === "sync_allow_clicking") {
          state.allowClicking = !!msg.enabled;
          updateAllowClickingUI();
        } else if (msg.type === "pong") {
          if (state.approved) {
            const rtt = Math.max(1, Math.round(performance.now() - msg.t));
            el.connLabel.textContent = `LIVE · ${rtt}MS`;
          }
        } else if (msg.type === "sync_backdrop") {
          state.backdrop = msg.mode;
          syncBackdropButtons();
        } else if (msg.type === "server_shutdown") {
          state.serverStopped = true;
          state.connected = false;
          state.approved = false;
          state.gyroActive = false;
          clearInterval(pingTimer);
          clearTimeout(reconnectTimer);
          el.connDot.className = "status-dot error";
          el.connLabel.textContent = "SERVER STOPPED";
          el.gyroToggleBtn.classList.remove("active");
          el.gyroBtnText.textContent = "OFF";
          showLockGate("PC SERVER STOPPED", "Air Mouse has been shut down on your PC.", "✕ DISCONNECTED", true);
        }
      } catch (_) {}
    };

    ws.onclose = () => {
      state.connected = false;
      state.approved = false;
      clearInterval(pingTimer);
      el.connDot.className = "status-dot error";
      if (state.serverStopped || state.kicked) return;
      el.connLabel.textContent = "RECONNECTING...";
      showLockGate("RECONNECTING...", "Trying to reach your PC server...", "● RECONNECTING", false);
      reconnectTimer = setTimeout(connectWS, 1200);
    };

    ws.onerror = () => ws.close();
  }

  // ---------- Wake Lock ----------
  let wakeLock = null;
  async function requestWakeLock() {
    try {
      if ("wakeLock" in navigator && !wakeLock) {
        wakeLock = await navigator.wakeLock.request("screen");
        wakeLock.addEventListener("release", () => { wakeLock = null; });
      }
    } catch (_) {}
  }
  document.addEventListener("visibilitychange", () => {
    if (document.visibilityState === "visible" && state.gyroActive) requestWakeLock();
  });

  // ---------- Active Tool Helper ----------
  function currentDrawTool() {
    return state.spotEraserActive ? "eraser" : state.penTool;
  }

  function updateToolUI() {
    const toolNames = { pen: "PEN", marker: "MARKER", highlighter: "HIGHLIGHT", laser: "LASER", calligraphy: "BRUSH" };
    el.penColorChip.style.background = state.penColor;
    el.penLabel.textContent = toolNames[state.penTool] || "PEN";
    const prevName = toolNames[state.prevPenTool] || "LASER";
    if (el.penSub) el.penSub.textContent = `2× TAP → ${prevName} · TAP PENS`;

    if (state.kbdMoving) {
      el.triggerTitle.textContent = "✥ DRAG TO MOVE TEXT";
      el.triggerSub.textContent = "Slide pad or tilt phone, then tap PLACE ✓";
      el.triggerToolPill.textContent = "MOVE TEXT";
    } else if (!state.joyDrawOnPress) {
      el.triggerTitle.textContent = state.joyActive ? "MOVING FAST" : "FAST CURSOR PAD";
      el.triggerSub.textContent = "Instant 1:1 swipe to move cursor (or type with ⌨)";
      el.triggerToolPill.textContent = `${toolNames[state.penTool] || "PEN"} · HOVER`;
    } else if (state.spotEraserActive) {
      el.btnErase.classList.add("active-erase");
      el.eraseBadge.textContent = "BRUSH";
      el.eraseLabel.textContent = "ERASER ON";
      el.triggerDot.style.background = "#FFFFFF";
      el.triggerDot.style.boxShadow = "0 0 14px rgba(255,255,255,0.45)";
      el.triggerTitle.textContent = state.triggerPressed ? "ERASING ●" : "SLIDE TO ERASE";
      el.triggerSub.textContent = "Instant 1:1 hand movement · Works with Gyro too";
      el.triggerToolPill.textContent = "SPOT ERASER";
    } else {
      el.btnErase.classList.remove("active-erase");
      el.eraseBadge.textContent = "ALL";
      el.eraseLabel.textContent = "ERASE";
      el.triggerDot.style.background = state.penColor;
      el.triggerDot.style.boxShadow = `0 0 16px ${state.penColor}`;
      if (state.penTool === "laser") {
        el.triggerTitle.textContent = state.triggerPressed
          ? (state.padCenterLocked ? "GYRO LASER ACTIVE ●" : "PAD LASER ACTIVE ●")
          : "HOLD CENTER · OR SLIDE";
        el.triggerSub.textContent = state.padCenterLocked
          ? "Snapped at center · Move phone to aim laser"
          : "Hold center for Gyro laser · Slide wide for Pad";
        el.triggerToolPill.textContent = "LASER POINTER";
      } else {
        el.triggerTitle.textContent = state.triggerPressed
          ? (state.padCenterLocked ? "GYRO DRAWING ●" : "PAD DRAWING ●")
          : "HOLD CENTER · OR SLIDE";
        el.triggerSub.textContent = state.padCenterLocked
          ? "Snapped at center · Move phone with Gyro to draw"
          : "Hold center for Gyro draw · Slide wide for Pad draw";
        el.triggerToolPill.textContent = `${toolNames[state.penTool]} · ${state.penWidth}PX`;
      }
    }

    el.joyModePill.textContent = state.joyDrawOnPress ? "DRAW PAD" : "MOVE PAD";
    el.joyModePill.classList.toggle("cursor-only", !state.joyDrawOnPress);
    el.btnDrawTrigger.classList.toggle("drawing", state.triggerPressed);
    el.btnDrawTrigger.classList.toggle("center-locked", state.padCenterLocked);
    el.btnDrawTrigger.classList.toggle("moving-only", state.joyActive && !state.triggerPressed);

    document.querySelectorAll("#toolGrid .tool-chip").forEach((c) => {
      c.classList.toggle("active", c.dataset.tool === state.penTool && !state.spotEraserActive);
    });
    document.querySelectorAll("#colorRow .swatch").forEach((s) => {
      s.classList.toggle("active", s.dataset.color.toUpperCase() === state.penColor.toUpperCase());
    });
    el.widthSlider.value = String(state.penWidth);
    el.widthVal.textContent = `${state.penWidth} px`;
    syncToolConfigToPC();
  }

  // ---------- Portrait-First Gyroscope Air Mouse Engine (iOS WebKit + Android W3C) ----------
  function useAndroidW3CMapping() {
    if (state.gyroMode === "android") return true;
    if (state.gyroMode === "ios") return false;
    return !isIOS; // Auto: Chrome/Android follows W3C (alpha=Z, beta=X, gamma=Y); iOS Safari follows WebKit (alpha=X, beta=Y, gamma=Z)
  }

  async function enableGyro(silent = false) {
    requestWakeLock();
    if (typeof DeviceMotionEvent !== "undefined" && typeof DeviceMotionEvent.requestPermission === "function") {
      try {
        const res = await DeviceMotionEvent.requestPermission();
        if (res !== "granted") { if (!silent) showToast("GYRO PERMISSION DENIED"); return; }
        if (typeof DeviceOrientationEvent !== "undefined" && typeof DeviceOrientationEvent.requestPermission === "function") {
          try { await DeviceOrientationEvent.requestPermission(); } catch (_) {}
        }
      } catch (_) {
        if (!silent) showToast("OPEN OVER HTTPS FOR GYRO");
        return;
      }
    }

    if (!state.gyroPermissionGranted) {
      window.addEventListener("devicemotion", onDeviceMotion, { passive: true });
      window.addEventListener("deviceorientation", onDeviceOrientation, { passive: true });
      state.gyroPermissionGranted = true;
    }

    state.gyroActive = true;
    state.lastMotionTime = 0;
    el.gyroBanner.classList.add("hidden");
    el.gyroToggleBtn.classList.add("active");
    el.gyroBtnText.textContent = "ON";
    if (!silent) {
      haptic(18);
      showToast(isAndroid ? "ANDROID GYRO ACTIVE ✓" : "GYRO ACTIVE · READY");
    }
  }

  // Shared 3D gravity-projected orthonormal basis (used by both live Gyro AND Calibration Wizard!)
  function projectGyro3D(wx, wy, wz, ux, uy, uz, hasGravity) {
    let yawRate = wz;
    let pitchRate = wx;
    if (hasGravity) {
      yawRate = wx * ux + wy * uy + wz * uz;
      if (Math.abs(uz) > 0.88 && Math.abs(wy) > Math.abs(wz) * 1.2) {
        const flatWeight = Math.min(1.0, (Math.abs(uz) - 0.88) / 0.10);
        yawRate -= wy * flatWeight * 0.95;
      }
      const xyMag = Math.hypot(ux, uy);
      if (xyMag > 0.25) {
        const upBlend = Math.min(1.0, (xyMag - 0.25) / 0.35);
        const rx = (1.0 - upBlend) * 1.0 + upBlend * (uy / xyMag);
        const ry = upBlend * (-ux / xyMag);
        const rLen = Math.hypot(rx, ry) || 1.0;
        pitchRate = wx * (rx / rLen) + wy * (ry / rLen);
      } else {
        pitchRate = wx;
      }
    }
    return { yawRate, pitchRate };
  }

  // ---------- INTERACTIVE 5-STEP GYRO CALIBRATION WIZARD (CALM PACING + PER-STEP "DONE ✓" PAUSES) ----------
  const CAL_STEPS = [
    { key: "still", label: "BASELINE", arrow: "◎", dirClass: "",          title: "HOLD PHONE STILL",      desc: "Hold comfortably in your hand for 1.5s to zero out drift..." },
    { key: "up",    label: "UP",       arrow: "↑", dirClass: "dir-up",    title: "MOVE YOUR PHONE UP",    desc: "Slowly tilt or aim your phone upward ↑ until the bar fills" },
    { key: "down",  label: "DOWN",     arrow: "↓", dirClass: "dir-down",  title: "NOW MOVE DOWN",         desc: "Slowly tilt or aim your phone downward ↓ until the bar fills" },
    { key: "left",  label: "LEFT",     arrow: "←", dirClass: "dir-left",  title: "NOW MOVE LEFT",         desc: "Slowly move your phone to the left ← until the bar fills" },
    { key: "right", label: "RIGHT",    arrow: "→", dirClass: "dir-right", title: "NOW MOVE RIGHT",        desc: "Slowly move your phone to the right → until the bar fills" },
  ];

  const calWiz = {
    active: false,
    pausingBetweenSteps: false,
    stepIdx: 0,
    stepStartTs: 0,
    lastSampleTs: 0,
    stillSamples: [],
    rawBias: [0, 0, 0],
    progressDeg: 0,
    targetDeg: 38.0, // Comfortable sustained motion (~0.8–1.2s) instead of accidental instant flick!
    acc: null,
    stillTimer: null,
    pauseTimer: null,
    closeTimer: null,
  };

  function makeEmptyCalAcc() {
    const mk = () => ({ upY: 0, upP: 0, downY: 0, downP: 0, leftY: 0, leftP: 0, rightY: 0, rightP: 0 });
    return { android: mk(), ios: mk() };
  }

  function renderCalWizardStep(idx, mode = "step", doneLabel = "", nextHint = "") {
    const isFinalDone = mode === "final";
    const isStepDone = mode === "step_done";
    el.calStepDots.querySelectorAll(".cal-dot").forEach((dot, i) => {
      dot.classList.toggle("done", isFinalDone || i < idx || (isStepDone && i === idx));
      dot.classList.toggle("active", !isFinalDone && !isStepDone && i === idx);
    });
    el.calStage.classList.remove("dir-up", "dir-down", "dir-left", "dir-right", "done");

    if (isFinalDone) {
      el.calStage.classList.add("done");
      el.calArrow.textContent = "✓";
      el.calTitle.textContent = "CALIBRATED PERFECTLY ✓";
      el.calDesc.textContent = "Your phone is calibrated perfectly for Air Mouse!";
      el.calBarFill.style.width = "100%";
      el.calActionBtn.textContent = "DONE ✓";
      el.calActionBtn.classList.add("done");
      return;
    }

    if (isStepDone) {
      el.calStage.classList.add("done");
      el.calArrow.textContent = "✓";
      el.calTitle.textContent = `${doneLabel} DONE ✓`;
      el.calDesc.textContent = nextHint || "Great! Get ready for the next direction...";
      el.calBarFill.style.width = "100%";
      el.calActionBtn.textContent = "CANCEL";
      el.calActionBtn.classList.remove("done");
      return;
    }

    const st = CAL_STEPS[idx];
    if (st.dirClass) el.calStage.classList.add(st.dirClass);
    el.calArrow.textContent = st.arrow;
    el.calTitle.textContent = st.title;
    el.calDesc.textContent = st.desc;
    el.calBarFill.style.width = "0%";
    el.calActionBtn.textContent = "CANCEL";
    el.calActionBtn.classList.remove("done");
  }

  function closeCalibrationWizard() {
    calWiz.active = false;
    calWiz.pausingBetweenSteps = false;
    state.calibrating = false;
    clearInterval(calWiz.stillTimer);
    clearTimeout(calWiz.pauseTimer);
    clearTimeout(calWiz.closeTimer);
    el.calWizard.classList.remove("show");
    el.calibrateTopBtn.classList.remove("calibrating");
    el.settingsCalibrateBtn.textContent = "⊕ CALIBRATE GYRO (UP · DOWN · LEFT · RIGHT)";
    state.emaYaw = 0;
    state.emaPitch = 0;
    state.pendingDx = 0;
    state.pendingDy = 0;
    state.lastMotionTime = 0;
  }

  function completeCurrentStepWithPause() {
    if (!calWiz.active || calWiz.pausingBetweenSteps) return;
    calWiz.pausingBetweenSteps = true;
    const finishedStep = CAL_STEPS[calWiz.stepIdx];
    const nextStep = CAL_STEPS[calWiz.stepIdx + 1];
    const nextHint = nextStep
      ? `Relax your hand — next: ${nextStep.title} ${nextStep.arrow}`
      : "Finishing up your perfect calibration...";

    haptic([14, 28, 14], true);
    renderCalWizardStep(calWiz.stepIdx, "step_done", finishedStep ? finishedStep.label : "STEP", nextHint);

    const pauseMs = nextStep ? 1300 : 950;
    clearTimeout(calWiz.pauseTimer);
    calWiz.pauseTimer = setTimeout(() => {
      if (!calWiz.active) return;
      calWiz.pausingBetweenSteps = false;
      calWiz.stepIdx += 1;
      calWiz.stepStartTs = performance.now();
      calWiz.lastSampleTs = 0;
      calWiz.progressDeg = 0;
      if (calWiz.stepIdx >= CAL_STEPS.length) {
        finalizeCalibrationWizard();
        return;
      }
      haptic(12, true);
      renderCalWizardStep(calWiz.stepIdx, "step");
    }, pauseMs);
  }

  function finalizeCalibrationWizard() {
    calWiz.active = false;
    calWiz.pausingBetweenSteps = false;
    state.calibrating = false;
    clearInterval(calWiz.stillTimer);
    clearTimeout(calWiz.pauseTimer);

    // Pick the hardware mapping ("android" W3C vs "ios" WebKit), swapXY, and exact +/- signs from user's real UP/DOWN/LEFT/RIGHT moves!
    let best = { score: -Infinity, mode: isIOS ? "ios" : "android", swap: false, invX: false, invY: false };
    for (const mode of ["android", "ios"]) {
      const m = calWiz.acc[mode];
      const vPitch = m.upP - m.downP;
      const vYaw   = m.upY - m.downY;
      const hYaw   = m.leftY - m.rightY;
      const hPitch = m.leftP - m.rightP;
      const platformBonus = ((mode === "ios") === isIOS) ? 2.5 : 0;

      // Candidate A: normal (swapXY = false)
      const scoreNormal = Math.abs(vPitch) + Math.abs(hYaw) - 0.55 * (Math.abs(vYaw) + Math.abs(hPitch)) + platformBonus + 1.5;
      if (scoreNormal > best.score) {
        best = { score: scoreNormal, mode, swap: false, invX: hYaw < 0, invY: vPitch < 0 };
      }

      // Candidate B: swapped axes (swapXY = true)
      const scoreSwap = Math.abs(vYaw) + Math.abs(hPitch) - 0.55 * (Math.abs(vPitch) + Math.abs(hYaw)) + platformBonus;
      if (scoreSwap > best.score) {
        best = { score: scoreSwap, mode, swap: true, invX: hPitch < 0, invY: vYaw < 0 };
      }
    }

    state.gyroMode = best.mode;
    state.swapXY = best.swap;
    state.invertX = best.invX;
    state.invertY = best.invY;

    const [ba, bb, bg] = calWiz.rawBias;
    if (best.mode === "android") {
      state.biasWx = bb; state.biasWy = bg; state.biasWz = ba;
    } else {
      state.biasWx = ba; state.biasWy = bb; state.biasWz = bg;
    }
    state.autoBiasWx = state.biasWx;
    state.autoBiasWy = state.biasWy;
    state.autoBiasWz = state.biasWz;
    state.stillSinceTs = 0;
    state.isStationary = false;

    state.emaYaw = 0;
    state.emaPitch = 0;
    state.pendingDx = 0;
    state.pendingDy = 0;
    state.lastMotionTime = 0;
    state.lastOrientAlpha = null;
    state.lastOrientBeta = null;

    syncSettingsUI();
    sendJson({ type: "recenter" });
    scheduleSaveProfileToServer(true);

    renderCalWizardStep(CAL_STEPS.length, "final");
    el.calibrateTopBtn.classList.remove("calibrating");
    el.settingsCalibrateBtn.textContent = "⊕ CALIBRATE GYRO (UP · DOWN · LEFT · RIGHT)";
    haptic([16, 36, 20], true);
    showToast("PHONE CALIBRATED PERFECTLY ✓");

    clearTimeout(calWiz.closeTimer);
    calWiz.closeTimer = setTimeout(() => {
      el.calWizard.classList.remove("show");
    }, 2400);
  }

  function processCalibrationMotion(a, b, g, ux, uy, uz, hasGravity, now) {
    if (!calWiz.active || calWiz.pausingBetweenSteps) return;
    const step = CAL_STEPS[calWiz.stepIdx];
    if (!step) return;

    if (step.key === "still") {
      calWiz.stillSamples.push([a, b, g]);
      return;
    }

    // Calm 350ms settle pause when a new direction begins so hand reset doesn't falsely trigger it
    if (now - calWiz.stepStartTs < 350) {
      calWiz.lastSampleTs = now;
      return;
    }

    const dt = calWiz.lastSampleTs ? Math.min(0.05, Math.max(0.004, (now - calWiz.lastSampleTs) / 1000)) : 0.016;
    calWiz.lastSampleTs = now;

    const ca = a - calWiz.rawBias[0];
    const cb = b - calWiz.rawBias[1];
    const cg = g - calWiz.rawBias[2];
    const speedMag = Math.hypot(ca, cb, cg);
    if (speedMag < 13.0) return; // Wait for deliberate movement in requested direction

    const projAndroid = projectGyro3D(cb, cg, ca, ux, uy, uz, hasGravity);
    const projIOS     = projectGyro3D(ca, cb, cg, ux, uy, uz, hasGravity);

    const kY = step.key + "Y";
    const kP = step.key + "P";
    calWiz.acc.android[kY] += projAndroid.yawRate * dt;
    calWiz.acc.android[kP] += projAndroid.pitchRate * dt;
    calWiz.acc.ios[kY]     += projIOS.yawRate * dt;
    calWiz.acc.ios[kP]     += projIOS.pitchRate * dt;

    // Cap per-second progress rate (~45 deg/s) so each direction feels deliberate (~0.85s+) instead of an instant twitch!
    const effectiveRate = Math.min(48.0, speedMag);
    calWiz.progressDeg += effectiveRate * dt;
    const pct = Math.min(100, Math.round((calWiz.progressDeg / calWiz.targetDeg) * 100));
    el.calBarFill.style.width = `${pct}%`;

    if (calWiz.progressDeg >= calWiz.targetDeg) {
      completeCurrentStepWithPause();
    }
  }

  async function startCalibration() {
    if (!state.gyroPermissionGranted) {
      await enableGyro(true);
    }
    if (!state.gyroActive) {
      state.gyroActive = true;
      el.gyroToggleBtn.classList.add("active");
      el.gyroBtnText.textContent = "ON";
    }
    if (state.triggerPressed) endPenPress();
    el.settingsBackdrop.classList.remove("open");

    clearInterval(calWiz.stillTimer);
    clearTimeout(calWiz.pauseTimer);
    clearTimeout(calWiz.closeTimer);

    calWiz.active = true;
    calWiz.pausingBetweenSteps = false;
    state.calibrating = true;
    calWiz.stepIdx = 0;
    calWiz.stepStartTs = performance.now();
    calWiz.lastSampleTs = 0;
    calWiz.stillSamples = [];
    calWiz.rawBias = [0, 0, 0];
    calWiz.progressDeg = 0;
    calWiz.acc = makeEmptyCalAcc();

    el.calibrateTopBtn.classList.add("calibrating");
    el.calWizard.classList.add("show");
    renderCalWizardStep(0, "step");
    haptic(14, true);

    const stillMs = 1500;
    const t0 = performance.now();
    calWiz.stillTimer = setInterval(() => {
      if (!calWiz.active || calWiz.stepIdx !== 0 || calWiz.pausingBetweenSteps) {
        clearInterval(calWiz.stillTimer);
        return;
      }
      const pct = Math.min(100, Math.round(((performance.now() - t0) / stillMs) * 100));
      el.calBarFill.style.width = `${pct}%`;
      if (pct >= 100) {
        clearInterval(calWiz.stillTimer);
        if (calWiz.stillSamples.length >= 3) {
          let sa = 0, sb = 0, sg = 0;
          for (const s of calWiz.stillSamples) { sa += s[0]; sb += s[1]; sg += s[2]; }
          const n = calWiz.stillSamples.length;
          const clampB = (v) => Math.max(-8, Math.min(8, v));
          calWiz.rawBias = [clampB(sa / n), clampB(sb / n), clampB(sg / n)];
        }
        completeCurrentStepWithPause();
      }
    }, 35);
  }

  el.calActionBtn.addEventListener("click", () => {
    haptic(12, true);
    closeCalibrationWizard();
  });

  el.calibrateTopBtn.addEventListener("click", () => startCalibration());
  el.settingsCalibrateBtn.addEventListener("click", () => startCalibration());

  function toggleGyro() {
    if (!state.gyroPermissionGranted) { enableGyro(false); return; }
    state.gyroActive = !state.gyroActive;
    state.lastMotionTime = 0;
    state.pendingDx = 0;
    state.pendingDy = 0;
    if (!state.gyroActive && state.triggerPressed) endPenPress();
    el.gyroToggleBtn.classList.toggle("active", state.gyroActive);
    el.gyroBtnText.textContent = state.gyroActive ? "ON" : "OFF";
    haptic(12);
    showToast(state.gyroActive ? "GYRO RESUMED" : "GYRO PAUSED");
  }

  el.gyroBanner.addEventListener("click", () => enableGyro(false));
  el.gyroToggleBtn.addEventListener("click", toggleGyro);

  // Android / Non-iOS: auto-attach motion sensors immediately without needing to shake first!
  if (typeof DeviceMotionEvent !== "undefined" && typeof DeviceMotionEvent.requestPermission !== "function") {
    enableGyro(true);
  }

  function onDeviceMotion(e) {
    if (!state.connected || !state.approved) return;

    // Continuously track smoothed gravity pitch & roll angles (needed for Tilt-Lock Scroll even if gyro cursor paused!)
    const acc = e.accelerationIncludingGravity;
    let ux = 0, uy = 0, uz = 1, hasGravity = false;
    if (acc && acc.x !== null && acc.y !== null && acc.z !== null) {
      const gSign = isIOS ? -1 : 1;
      const gx = (acc.x || 0) * gSign;
      const gy = (acc.y || 0) * gSign;
      const gz = (acc.z || 0) * gSign;
      const mag = Math.hypot(gx, gy, gz);
      if (mag > 1.5) {
        hasGravity = true;
        ux = gx / mag;
        uy = gy / mag;
        uz = gz / mag;
        // Continuous gravity tilt angles in degrees (zero gimbal lock!)
        const rawPitch = Math.atan2(uy, uz) * (180 / Math.PI); // 0° flat, +90° upright
        const rawRoll  = Math.atan2(-ux, Math.hypot(uy, uz)) * (180 / Math.PI); // + = tilted right, - = tilted left
        if (!state.hasGravityAngle) {
          state.curPitchDeg = rawPitch;
          state.curRollDeg = rawRoll;
          state.hasGravityAngle = true;
        } else {
          state.curPitchDeg += (rawPitch - state.curPitchDeg) * 0.28;
          state.curRollDeg  += (rawRoll  - state.curRollDeg)  * 0.28;
        }
      }
    }

    // When holding RECENTER/SCROLL, flushLoop handles continuous angle-locked tilt scrolling smoothly at 60fps!
    if (state.scrollHolding) return;
    if (!state.gyroActive) return;

    const rr = e.rotationRate;
    if (!rr) return;

    const a = rr.alpha || 0, b = rr.beta || 0, g = rr.gamma || 0;
    if (a === 0 && b === 0 && g === 0) return;
    state.receivedRotationRate = true;

    const now = performance.now();

    // If Interactive Calibration Wizard is open, feed live motion into STILL -> UP -> DOWN -> LEFT -> RIGHT steps!
    if (state.calibrating && calWiz.active) {
      processCalibrationMotion(a, b, g, ux, uy, uz, hasGravity, now);
      return;
    }

    // Platform-normalized (X=pitch, Y=roll, Z=yaw) angular rates in deg/s:
    //   - Android Chrome (W3C spec): alpha = Z (yaw), beta = X (pitch), gamma = Y (roll)
    //   - iOS Safari (WebKit):       alpha = X (pitch), beta = Y (roll), gamma = Z (yaw)
    const androidW3C = useAndroidW3CMapping();
    const rawWx = androidW3C ? b : a;
    const rawWy = androidW3C ? g : b;
    const rawWz = androidW3C ? a : g;

    const dt = state.lastMotionTime ? Math.min(0.05, Math.max(0.004, (now - state.lastMotionTime) / 1000)) : 0.016;
    state.lastMotionTime = now;

    // Continuous Online Auto-Drift Cancellation (zeros out resting thermal/MEMS drift automatically!)
    const wx = rawWx - state.autoBiasWx;
    const wy = rawWy - state.autoBiasWy;
    const wz = rawWz - state.autoBiasWz;
    const raw3dMag = Math.hypot(wx, wy, wz);

    if (raw3dMag < 2.6) {
      if (!state.stillSinceTs) state.stillSinceTs = now;
      const stillDur = now - state.stillSinceTs;
      if (stillDur > 300) {
        // Gently adapt zero-rate bias while phone is resting still -> 0.000 deg/s drift!
        state.autoBiasWx += (rawWx - state.autoBiasWx) * 0.06;
        state.autoBiasWy += (rawWy - state.autoBiasWy) * 0.06;
        state.autoBiasWz += (rawWz - state.autoBiasWz) * 0.06;
        state.autoBiasWx = Math.max(-10, Math.min(10, state.autoBiasWx));
        state.autoBiasWy = Math.max(-10, Math.min(10, state.autoBiasWy));
        state.autoBiasWz = Math.max(-10, Math.min(10, state.autoBiasWz));
      }
      if (stillDur > 480) {
        state.isStationary = true;
      }
    } else {
      state.stillSinceTs = 0;
      state.isStationary = false;
    }

    let { yawRate, pitchRate } = projectGyro3D(wx, wy, wz, ux, uy, uz, hasGravity);

    if (state.swapXY) { const tmp = yawRate; yawRate = pitchRate; pitchRate = tmp; }

    // Suppress gyro micro-shake ONLY while finger is actively sliding on the Draw Pad (never after release!)
    if (state.joyActive && !state.padCenterLocked && (now - state.padLastMoveTs) < 160) {
      state.emaYaw = 0;
      state.emaPitch = 0;
      return;
    }

    // Wake threshold when resting stationary (eliminates ALL idle drift when 2+ devices or a physical mouse are connected!)
    const deadzone = state.isStationary ? 2.15 : 1.15;
    const rawMag = Math.hypot(yawRate, pitchRate);
    if (rawMag < deadzone) {
      state.emaYaw *= 0.30;
      state.emaPitch *= 0.30;
      return;
    }
    state.isStationary = false;

    // Crisp, consistent precision response curve (tight tracking for small moves, smooth glide for wide sweeps)
    const normSpeed = Math.max(0, rawMag - deadzone);
    const alpha = Math.min(0.84, 0.44 + normSpeed / 95.0);
    state.emaYaw += (yawRate - state.emaYaw) * alpha;
    state.emaPitch += (pitchRate - state.emaPitch) * alpha;

    const accel = 1.0 + Math.min(1.55, normSpeed / 72.0);
    const baseGain = 38.0 * state.sensitivity * accel;

    const dx = (state.invertX ? 1 : -1) * state.emaYaw * dt * baseGain;
    const dy = (state.invertY ? 1 : -1) * state.emaPitch * dt * baseGain;
    state.pendingDx += dx;
    state.pendingDy += dy;
    if (sendBinaryMove(state.pendingDx, state.pendingDy)) {
      state.pendingDx = 0;
      state.pendingDy = 0;
    } else {
      // Prevent stale delta backlog if WebSocket briefly saturates
      state.pendingDx = Math.max(-120, Math.min(120, state.pendingDx));
      state.pendingDy = Math.max(-120, Math.min(120, state.pendingDy));
    }
  }

  function onDeviceOrientation(e) {
    if (!state.gyroActive || !state.connected || state.receivedRotationRate) return;
    if (e.alpha === null || e.beta === null) return;
    if (state.lastOrientAlpha === null) { state.lastOrientAlpha = e.alpha; state.lastOrientBeta = e.beta; return; }
    let dAlpha = e.alpha - state.lastOrientAlpha;
    if (dAlpha > 180) dAlpha -= 360;
    if (dAlpha < -180) dAlpha += 360;
    const dBeta = e.beta - state.lastOrientBeta;
    state.lastOrientAlpha = e.alpha;
    state.lastOrientBeta = e.beta;
    if (Math.hypot(dAlpha, dBeta) < 0.08) return;
    const gain = 24 * state.sensitivity;
    state.pendingDx += (state.invertX ? 1 : -1) * dAlpha * gain;
    state.pendingDy += (state.invertY ? 1 : -1) * dBeta * gain;
  }

  // ---------- CENTER-SNAP GYRO TRIGGER + DIRECT 1:1 WHITEBOARD DRAW PAD ----------
  let triggerPointerId = null;
  let padStartX = 0, padStartY = 0;
  let padLastX = 0, padLastY = 0;
  let padStartedCenter = false;
  let padBrokenFree = false;
  let arenaCenterX = 0, arenaCenterY = 0, arenaHalfW = 100, arenaHalfH = 55;

  function setKnobOffset(px, py, spring) {
    el.joyKnob.classList.toggle("spring-back", !!spring);
    el.joyKnob.style.transform = `translate3d(${px.toFixed(1)}px, ${py.toFixed(1)}px, 0)`;
  }

  function beginPenPress() {
    if (state.triggerPressed) return;
    state.triggerPressed = true;
    haptic(12);
    sendJson({ type: "air_stroke_start", tool: currentDrawTool(), color: state.penColor, width: state.penWidth });
    updateToolUI();
  }

  function endPenPress() {
    if (!state.triggerPressed) return;
    state.triggerPressed = false;
    sendJson({ type: "air_stroke_end" });
    updateToolUI();
  }

  el.joyModePill.addEventListener("pointerdown", (e) => {
    e.stopPropagation();
    e.preventDefault();
    haptic(12);
    state.joyDrawOnPress = !state.joyDrawOnPress;
    if (!state.joyDrawOnPress && state.triggerPressed) endPenPress();
    updateToolUI();
    showToast(state.joyDrawOnPress ? "DRAW PAD: HOLD CENTER FOR GYRO · SLIDE FOR PAD" : "MOVE PAD: FAST CURSOR ONLY");
  });

  el.btnDrawTrigger.addEventListener("pointerdown", (e) => {
    if (state.editMode) return;
    if (e.target.closest("#joyModePill")) return;
    e.preventDefault();
    if (triggerPointerId !== null) return;
    triggerPointerId = e.pointerId;
    try { el.btnDrawTrigger.setPointerCapture(e.pointerId); } catch (_) {}

    // If keyboard is open in MOVE TEXT mode, do NOT commit or start an ink stroke — drag the text instead!
    if (state.kbdOpen && !state.kbdMoving && el.kbdInput.value.length > 0) {
      sendJson({ type: "text_commit" });
      el.kbdInput.value = "";
      state.kbdDirty = false;
    }

    const arenaRect = el.joyArena.getBoundingClientRect();
    const knobRect = el.joyKnob.getBoundingClientRect();
    arenaCenterX = arenaRect.left + arenaRect.width * 0.5;
    arenaCenterY = arenaRect.top + arenaRect.height * 0.5;
    arenaHalfW = Math.max(30, (arenaRect.width - knobRect.width) * 0.5);
    arenaHalfH = Math.max(22, (arenaRect.height - knobRect.height) * 0.5);

    padStartX = e.clientX;
    padStartY = e.clientY;
    padLastX = e.clientX;
    padLastY = e.clientY;
    state.emaPadDx = 0;
    state.emaPadDy = 0;
    state.joyActive = true;

    // Check if finger pressed inside the Center Snap Zone -> lock strictly at (0,0) for zero-jitter Gyro drawing!
    const distFromCenter = Math.hypot(e.clientX - arenaCenterX, e.clientY - arenaCenterY);
    const centerSnapRadius = Math.max(46, Math.min(arenaHalfW, arenaHalfH) * 0.56);
    padStartedCenter = distFromCenter <= centerSnapRadius;
    padBrokenFree = false;
    state.padCenterLocked = padStartedCenter;

    if (padStartedCenter) {
      state.joyNx = 0;
      state.joyNy = 0;
      setKnobOffset(0, 0, false);
    } else {
      const visX = Math.max(-arenaHalfW, Math.min(arenaHalfW, e.clientX - arenaCenterX));
      const visY = Math.max(-arenaHalfH, Math.min(arenaHalfH, e.clientY - arenaCenterY));
      state.joyNx = visX / arenaHalfW;
      state.joyNy = visY / arenaHalfH;
      setKnobOffset(visX, visY, false);
    }

    if (state.kbdMoving) {
      haptic(10);
      updateToolUI();
    } else if (state.joyDrawOnPress) {
      beginPenPress();
    } else {
      haptic(10);
      updateToolUI();
    }
  });

  el.btnDrawTrigger.addEventListener("pointermove", (e) => {
    if (e.pointerId !== triggerPointerId || !state.joyActive) return;
    e.preventDefault();

    const events = typeof e.getCoalescedEvents === "function" ? e.getCoalescedEvents() : [e];
    const latest = events[events.length - 1] || e;

    // Center-Snap Deadzone: slight finger pressure/movement NEVER nudges the cursor or blocks Gyro!
    // User must intentionally slide out past the snap threshold to switch into Direct Pad Drawing.
    if (!padBrokenFree) {
      const dragDist = Math.hypot(latest.clientX - padStartX, latest.clientY - padStartY);
      const breakFreeThreshold = padStartedCenter ? 26 : 10;
      if (dragDist < breakFreeThreshold) {
        if (padStartedCenter) {
          state.joyNx = 0;
          state.joyNy = 0;
          setKnobOffset(0, 0, false);
        }
        return;
      }
      // Broke free cleanly into Pad Drawing Mode — reset origin so cursor doesn't jump!
      padBrokenFree = true;
      state.padCenterLocked = false;
      padLastX = latest.clientX;
      padLastY = latest.clientY;
      haptic(8);
      updateToolUI();
      return;
    }

    let totalDx = 0;
    let totalDy = 0;
    let lastClientX = padLastX;
    let lastClientY = padLastY;

    for (let i = 0; i < events.length; i++) {
      const ev = events[i];
      const rx = ev.clientX - padLastX;
      const ry = ev.clientY - padLastY;
      padLastX = ev.clientX;
      padLastY = ev.clientY;
      lastClientX = ev.clientX;
      lastClientY = ev.clientY;

      const stepDist = Math.hypot(rx, ry);
      if (stepDist < 0.25) continue;
      // Bigger, faster movement (4.4x–7.8x) with smooth low-pass damping so lines stay silky!
      const boost = 1.0 + Math.min(0.85, stepDist / 15.0);
      const gain = 4.4 * state.sensitivity * boost;
      totalDx += rx * gain;
      totalDy += ry * gain;
    }

    const visX = Math.max(-arenaHalfW, Math.min(arenaHalfW, lastClientX - arenaCenterX));
    const visY = Math.max(-arenaHalfH, Math.min(arenaHalfH, lastClientY - arenaCenterY));
    state.joyNx = visX / arenaHalfW;
    state.joyNy = visY / arenaHalfH;
    setKnobOffset(visX, visY, false);

    if (Math.abs(totalDx) >= 0.1 || Math.abs(totalDy) >= 0.1) {
      state.padLastMoveTs = performance.now();
      // Smooth touch deltas lightly so fast hand strokes look clean & unjagged
      state.emaPadDx = state.emaPadDx * 0.35 + totalDx * 0.65;
      state.emaPadDy = state.emaPadDy * 0.35 + totalDy * 0.65;
      state.pendingDx += state.emaPadDx;
      state.pendingDy += state.emaPadDy;
      if (sendBinaryMove(state.pendingDx, state.pendingDy)) {
        state.pendingDx = 0;
        state.pendingDy = 0;
      }
    }
  });

  const releaseTrigger = (e) => {
    if (e && e.pointerId !== undefined && triggerPointerId !== null && e.pointerId !== triggerPointerId) return;
    if (triggerPointerId === null && !state.joyActive) return;
    triggerPointerId = null;
    state.joyActive = false;
    state.padCenterLocked = false;
    padStartedCenter = false;
    padBrokenFree = false;
    state.joyNx = 0;
    state.joyNy = 0;
    state.emaPadDx = 0;
    state.emaPadDy = 0;
    state.padLastMoveTs = 0;
    // Reset gyro filter & pending delta cleanly so gyro resumes immediately at full precision!
    state.emaYaw = 0;
    state.emaPitch = 0;
    state.pendingDx = 0;
    state.pendingDy = 0;
    state.lastMotionTime = 0;
    setKnobOffset(0, 0, true);
    if (state.triggerPressed) endPenPress();
    else updateToolUI();

    // Only re-anchor fresh text if NOT actively moving existing text!
    if (state.kbdOpen && !state.kbdMoving) {
      state.cursorMovedSinceTextAnchor = false;
      sendJson({ type: "text_begin", color: state.penColor, fontSize: state.kbdFontSize });
    }
  };
  el.btnDrawTrigger.addEventListener("pointerup", releaseTrigger);
  el.btnDrawTrigger.addEventListener("pointercancel", releaseTrigger);
  el.btnDrawTrigger.addEventListener("lostpointercapture", releaseTrigger);

  // ---------- Unified Tap & Long-Press Helper ----------
  function bindTapHold(element, { holdMs = 420, ignoreSelector, onTap, onDoubleTap, onHold, onUp }) {
    let timer = null, held = false, activePointer = null, lastTapTime = 0;

    element.addEventListener("pointerdown", (e) => {
      if (state.editMode) return;
      if (ignoreSelector && e.target.closest(ignoreSelector)) return;
      e.preventDefault();
      activePointer = e.pointerId;
      try { element.setPointerCapture(e.pointerId); } catch (_) {}
      held = false;
      element.classList.add("pressed");
      clearTimeout(timer);
      timer = setTimeout(() => { held = true; haptic(22); if (onHold) onHold(e); }, holdMs);
    });

    const finish = (e, cancelled) => {
      if (activePointer !== e.pointerId) return;
      activePointer = null;
      clearTimeout(timer);
      element.classList.remove("pressed");
      if (onUp) onUp(e, held, cancelled);
      if (!cancelled && !held) {
        const now = performance.now();
        if (onDoubleTap && now - lastTapTime < 280) {
          lastTapTime = 0;
          haptic([12, 28, 12]);
          onDoubleTap(e);
        } else {
          lastTapTime = now;
          haptic(10);
          if (onTap) onTap(e);
        }
      }
    };
    element.addEventListener("pointerup", (e) => finish(e, false));
    element.addEventListener("pointercancel", (e) => finish(e, true));
  }

  // ---------- BUTTONS 01-04 & EXTRAS ----------
  function swapToPreviousTool() {
    const toolNames = { pen: "PEN", marker: "MARKER", highlighter: "HIGHLIGHT", laser: "LASER", calligraphy: "BRUSH" };
    if (state.triggerPressed) endPenPress();
    state.spotEraserActive = false;
    const prev = (state.prevPenTool && state.prevPenTool !== state.penTool)
      ? state.prevPenTool
      : (state.penTool === "laser" ? "pen" : "laser");
    state.prevPenTool = state.penTool;
    state.penTool = prev;
    updateToolUI();
    scheduleSaveProfileToServer();
    haptic([12, 26, 12], true);
    showToast(`${toolNames[state.penTool] || state.penTool.toUpperCase()}  (2× → ${toolNames[state.prevPenTool] || state.prevPenTool.toUpperCase()})`);
  }

  // Button 01 (Tool / Laser / Pen): Single Tap or Hold opens Pen Options; Double-Tap swaps Current <-> Previous Tool!
  {
    let penPtr = null, penHoldTimer = null, penSingleTapTimer = null, penHeld = false, penLastTapTs = 0;

    el.btnPen.addEventListener("pointerdown", (e) => {
      if (state.editMode) return;
      e.preventDefault();
      penPtr = e.pointerId;
      try { el.btnPen.setPointerCapture(e.pointerId); } catch (_) {}
      penHeld = false;
      el.btnPen.classList.add("pressed");
      clearTimeout(penHoldTimer);
      penHoldTimer = setTimeout(() => {
        penHeld = true;
        clearTimeout(penSingleTapTimer);
        penLastTapTs = 0;
        haptic(20);
        openPenSheet();
      }, 340);
    });

    const endPenBtn = (e, cancelled) => {
      if (penPtr !== e.pointerId) return;
      penPtr = null;
      clearTimeout(penHoldTimer);
      el.btnPen.classList.remove("pressed");
      if (cancelled || penHeld) return;

      const now = performance.now();
      if (now - penLastTapTs < 320) {
        // Double-press -> immediately swap to previous tool (e.g. LASER <-> PEN) without opening sheet!
        clearTimeout(penSingleTapTimer);
        penLastTapTs = 0;
        swapToPreviousTool();
      } else {
        penLastTapTs = now;
        clearTimeout(penSingleTapTimer);
        penSingleTapTimer = setTimeout(() => {
          penLastTapTs = 0;
          haptic(10);
          if (state.spotEraserActive) {
            state.spotEraserActive = false;
            updateToolUI();
            showToast(`${state.penTool.toUpperCase()} ACTIVE`);
            return;
          }
          openPenSheet();
        }, 250);
      }
    };
    el.btnPen.addEventListener("pointerup", (e) => endPenBtn(e, false));
    el.btnPen.addEventListener("pointercancel", (e) => endPenBtn(e, true));
  }

  bindTapHold(el.btnErase, {
    holdMs: 420,
    onTap: () => {
      if (state.spotEraserActive) {
        state.spotEraserActive = false;
        updateToolUI();
        showToast("SPOT ERASER OFF");
        return;
      }
      if (state.kbdOpen) el.kbdInput.value = "";
      sendJson({ type: "clear" });
      showToast("ERASED ALL");
    },
    onHold: () => {
      state.spotEraserActive = !state.spotEraserActive;
      updateToolUI();
      showToast(state.spotEraserActive ? "SPOT ERASER ON" : "SPOT ERASER OFF");
    },
  });

  el.redoTrigger.addEventListener("pointerdown", (e) => {
    if (state.editMode) return;
    e.stopPropagation();
    e.preventDefault();
    haptic(10);
    sendJson({ type: "redo" });
    showToast("REDO");
  });

  bindTapHold(el.btnUndo, {
    holdMs: 440,
    ignoreSelector: "#redoTrigger",
    onTap: () => {
      if (state.kbdOpen && el.kbdInput.value.length > 0) {
        el.kbdInput.value = "";
      }
      sendJson({ type: "undo" });
      showToast("UNDO");
    },
    onHold: () => {
      if (state.kbdOpen) el.kbdInput.value = "";
      sendJson({ type: "clear" });
      showToast("UNDO ALL · CLEARED");
    },
  });

  bindTapHold(el.btnClick, {
    holdMs: 420,
    onTap: () => {
      if (!state.allowClicking) { showToast("WHITEBOARD ONLY · TAP CLICK OFF TO ENABLE"); return; }
      sendJson({ type: "click", button: "left" });
    },
    onDoubleTap: () => {
      if (!state.allowClicking) { showToast("WHITEBOARD ONLY · TAP CLICK OFF TO ENABLE"); return; }
      sendJson({ type: "click", button: "double" });
      showToast("DOUBLE CLICK");
    },
    onHold: () => {
      if (!state.allowClicking) { showToast("WHITEBOARD ONLY · TAP CLICK OFF TO ENABLE"); return; }
      sendJson({ type: "click", button: "right" });
      showToast("RIGHT CLICK");
    },
  });

  // ---------- EXTRA BUTTON 1: RECENTER / SCROLL (Double-Tap glows RECENTER · Hold renames to SCROLL) ----------
  let recPointerId = null;
  let recHoldTimer = null;
  let recGlowTimer = null;
  let recLastTapTs = 0;
  let recStartX = 0, recStartY = 0;

  function setRecenterButtonMode(mode) {
    if (mode === "scroll") {
      el.btnExtra1.classList.add("scroll-active");
      el.btnExtra1.classList.remove("recenter-glow");
      el.recenterIcon.textContent = "↕";
      el.recenterWord.style.display = "none";
      el.recenterSlash.style.display = "none";
      el.scrollWord.style.display = "inline";
      el.scrollWord.textContent = "SCROLL";
      el.recenterSub.textContent = "TILT PHONE OR SLIDE ↕ ↔";
    } else {
      el.btnExtra1.classList.remove("scroll-active");
      el.recenterIcon.textContent = "◎";
      el.recenterWord.style.display = "inline";
      el.recenterSlash.style.display = "inline";
      el.scrollWord.style.display = "inline";
      el.scrollWord.textContent = "SCROLL";
      el.recenterSub.textContent = "2× TAP · HOLD SCROLL";
    }
  }

  function triggerRecenterGlow() {
    clearTimeout(recGlowTimer);
    el.btnExtra1.classList.add("recenter-glow");
    recGlowTimer = setTimeout(() => {
      el.btnExtra1.classList.remove("recenter-glow");
    }, 750);
  }

  function activateRecenterScroll() {
    if (state.scrollHolding) return;
    state.scrollHolding = true;
    state.scrollAccumX = 0;
    state.scrollAccumY = 0;
    state.scrollTouchVelX = 0;
    state.scrollTouchVelY = 0;
    // Lock current phone angle as neutral 0° — slight tilt up/down/left/right auto-scrolls continuously!
    state.scrollBasePitch = state.curPitchDeg;
    state.scrollBaseRoll = state.curRollDeg;
    el.btnExtra1.classList.add("active");
    setRecenterButtonMode("scroll");
    haptic(22, true);
    showToast("SCROLL ACTIVE · TILT OR SLIDE ↕ ↔");
  }

  el.btnExtra1.addEventListener("pointerdown", (e) => {
    if (state.editMode) return;
    e.preventDefault();
    if (recPointerId !== null) return;
    recPointerId = e.pointerId;
    try { el.btnExtra1.setPointerCapture(e.pointerId); } catch (_) {}
    recStartX = e.clientX;
    recStartY = e.clientY;
    el.btnExtra1.classList.add("pressed");
    clearTimeout(recHoldTimer);
    recHoldTimer = setTimeout(activateRecenterScroll, 230);
  });

  el.btnExtra1.addEventListener("pointermove", (e) => {
    if (e.pointerId !== recPointerId) return;
    e.preventDefault();
    const ox = e.clientX - recStartX;
    const oy = e.clientY - recStartY;

    if (!state.scrollHolding) {
      if (Math.hypot(ox, oy) >= 8) {
        clearTimeout(recHoldTimer);
        activateRecenterScroll();
      } else {
        return;
      }
    }

    // Velocity touch scroll from thumb displacement (works cleanly even near the bottom edge!)
    const dead = 8;
    state.scrollTouchVelY = Math.abs(oy) > dead ? (-Math.sign(oy) * Math.min(900, (Math.abs(oy) - dead) * 14) * state.sensitivity) : 0;
    state.scrollTouchVelX = Math.abs(ox) > dead ? (Math.sign(ox) * Math.min(900, (Math.abs(ox) - dead) * 14) * state.sensitivity) : 0;
  });

  const endRecenter = (e, cancelled) => {
    if (e.pointerId !== recPointerId) return;
    recPointerId = null;
    clearTimeout(recHoldTimer);
    el.btnExtra1.classList.remove("pressed");
    el.btnExtra1.classList.remove("active");

    if (state.scrollHolding) {
      state.scrollHolding = false;
      state.scrollAccumX = 0;
      state.scrollAccumY = 0;
      state.scrollTouchVelX = 0;
      state.scrollTouchVelY = 0;
      setRecenterButtonMode("idle");
      haptic(14, true); // Crisp release haptic so user feels auto-scroll stop!
      return;
    }

    if (!cancelled) {
      const now = performance.now();
      if (now - recLastTapTs < 360) {
        // Double-tap (tap-tap) ONLY recenters the cursor & glows RECENTER!
        recLastTapTs = 0;
        sendJson({ type: "recenter" });
        state.lastOrientAlpha = null;
        state.lastOrientBeta = null;
        triggerRecenterGlow();
        haptic([12, 26, 12], true);
        showToast("RECENTERED ✓");
      } else {
        recLastTapTs = now;
        showToast("DOUBLE-TAP TO RECENTER · HOLD FOR SCROLL");
      }
    }
  };

  el.btnExtra1.addEventListener("pointerup", (e) => endRecenter(e, false));
  el.btnExtra1.addEventListener("pointercancel", (e) => endRecenter(e, true));

  bindTapHold(el.btnExtra2, {
    holdMs: 420,
    onTap: () => { sendJson({ type: "slide", dir: "next" }); showToast("NEXT SLIDE ▶"); },
    onHold: () => { sendJson({ type: "slide", dir: "prev" }); showToast("◀ PREV SLIDE"); },
  });

  // ---------- Multi-Pen Sheet ----------
  function openPenSheet() { el.penSheetBackdrop.classList.add("open"); }
  function closePenSheet() { el.penSheetBackdrop.classList.remove("open"); }
  el.closePenSheet.addEventListener("click", closePenSheet);
  el.penSheetBackdrop.addEventListener("click", (e) => { if (e.target === el.penSheetBackdrop) closePenSheet(); });

  el.toolGrid.querySelectorAll(".tool-chip").forEach((chip) => {
    chip.addEventListener("click", () => {
      haptic(12);
      const nextTool = chip.dataset.tool;
      if (nextTool && nextTool !== state.penTool) {
        state.prevPenTool = state.penTool;
        state.penTool = nextTool;
      }
      state.spotEraserActive = false;
      updateToolUI();
      scheduleSaveProfileToServer();
      showToast(`${state.penTool.toUpperCase()} SELECTED`);
    });
  });

  el.colorRow.querySelectorAll(".swatch").forEach((sw) => {
    sw.addEventListener("click", () => {
      haptic(10);
      state.penColor = sw.dataset.color;
      updateToolUI();
      scheduleSaveProfileToServer();
      if (state.kbdOpen) {
        sendJson({ type: "text_update", text: el.kbdInput.value, color: state.penColor, fontSize: state.kbdFontSize });
      }
    });
  });

  el.widthSlider.addEventListener("input", () => {
    state.penWidth = parseInt(el.widthSlider.value, 10);
    updateToolUI();
    scheduleSaveProfileToServer();
  });

  // ---------- Settings Sheet ----------
  function syncSettingsUI() {
    el.sensSlider.value = String(state.sensitivity);
    el.sensVal.textContent = `${state.sensitivity.toFixed(1)}x`;
    el.invertXBtn.textContent = `INV X: ${state.invertX ? "ON" : "OFF"}`;
    el.invertXBtn.classList.toggle("active", state.invertX);
    el.invertYBtn.textContent = `INV Y: ${state.invertY ? "ON" : "OFF"}`;
    el.invertYBtn.classList.toggle("active", state.invertY);
    el.swapXYBtn.textContent = `SWAP: ${state.swapXY ? "ON" : "OFF"}`;
    el.swapXYBtn.classList.toggle("active", state.swapXY);
    document.querySelectorAll("[data-gyro-mode]").forEach((b) => {
      b.classList.toggle("active", b.dataset.gyroMode === state.gyroMode);
    });
    el.phoneNameInput.value = state.deviceName;
    updateAllowClickingUI();
    syncBackdropButtons();
  }

  function syncBackdropButtons() {
    document.querySelectorAll("[data-backdrop]").forEach((b) => {
      b.classList.toggle("active", b.dataset.backdrop === state.backdrop);
    });
  }

  el.settingsBtn.addEventListener("click", () => { haptic(10); el.settingsBackdrop.classList.add("open"); });
  const closeSettings = () => {
    haptic(10);
    el.phoneNameInput.blur();
    el.settingsBackdrop.classList.remove("open");
  };
  el.closeSettingsSheet.addEventListener("click", closeSettings);
  el.closeSettingsBottomBtn.addEventListener("click", closeSettings);
  el.settingsBackdrop.addEventListener("click", (e) => { if (e.target === el.settingsBackdrop) closeSettings(); });

  el.sensSlider.addEventListener("input", () => {
    state.sensitivity = parseFloat(el.sensSlider.value);
    el.sensVal.textContent = `${state.sensitivity.toFixed(1)}x`;
    scheduleSaveProfileToServer();
  });

  el.invertXBtn.addEventListener("click", () => {
    haptic(10); state.invertX = !state.invertX;
    syncSettingsUI();
    scheduleSaveProfileToServer();
  });
  el.invertYBtn.addEventListener("click", () => {
    haptic(10); state.invertY = !state.invertY;
    syncSettingsUI();
    scheduleSaveProfileToServer();
  });
  el.swapXYBtn.addEventListener("click", () => {
    haptic(10); state.swapXY = !state.swapXY;
    syncSettingsUI();
    scheduleSaveProfileToServer();
  });

  document.querySelectorAll("[data-gyro-mode]").forEach((b) => {
    b.addEventListener("click", () => {
      haptic(10);
      state.gyroMode = b.dataset.gyroMode || "auto";
      syncSettingsUI();
      scheduleSaveProfileToServer();
      const label = state.gyroMode === "auto"
        ? (isIOS ? "AUTO (iOS WEBKIT)" : "AUTO (ANDROID W3C)")
        : state.gyroMode.toUpperCase();
      showToast(`GYRO MODE: ${label}`);
    });
  });

  document.querySelectorAll("[data-backdrop]").forEach((b) => {
    b.addEventListener("click", () => {
      haptic(10);
      state.backdrop = b.dataset.backdrop;
      syncBackdropButtons();
      sendJson({ type: "backdrop", mode: state.backdrop });
      showToast(`BACKDROP: ${b.textContent}`);
    });
  });

  // Phone-only Quit: forgets/disconnects ONLY this phone (PC server stays running, reconnecting requires PC Accept!)
  el.quitClientBtn.addEventListener("click", () => {
    haptic(18, true);
    state.kicked = true;
    state.approved = false;
    state.gyroActive = false;
    if (state.triggerPressed) endPenPress();
    el.gyroToggleBtn.classList.remove("active");
    el.gyroBtnText.textContent = "OFF";
    sendJson({ type: "client_quit" });
    el.settingsBackdrop.classList.remove("open");
    showLockGate(
      "PHONE DISCONNECTED",
      "This phone has been forgotten. You can close this browser tab — reconnecting will require clicking <strong>✓ ACCEPT</strong> on your PC.",
      "✓ SAFELY DISCONNECTED",
      false,
      true
    );
    // Attempt to close the tab if allowed by the mobile browser
    setTimeout(() => { try { window.close(); } catch (_) {} }, 180);
  });

  // ---------- Init ----------
  applyLayoutFromState();
  applyTheme(state.theme);
  updateToolUI();
  syncSettingsUI();
  updateFullscreenUI();
  applyOneHandMode(state.oneHand, false);
  connectWS();
})();
