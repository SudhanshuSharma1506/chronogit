/* ChronoGit 2.5D Isometric City Engine & Studio Controller */
(() => {
  "use strict";

  const canvas = document.getElementById("city-canvas");
  const ctx = canvas.getContext("2d");

  const state = {
    model: null,
    commitIndex: 0,
    playing: false,
    speed: 2,
    lastStepAt: 0,
    lens: "language", // language | hotspot | author | recency
    selectedId: null,
    hoveredId: null,
    cam: {
      x: 0,
      y: 0,
      zoom: 0.92,
      angle: Math.PI / 4, // 45deg isometric default
      tilt: 0.52,
    },
    drag: {
      active: false,
      mode: "pan",
      startX: 0,
      startY: 0,
      camX: 0,
      camY: 0,
      camAngle: 0,
      moved: false,
    },
    buildingRuntime: [], // per-building live simulation state
    hitRegions: [], // screen polygons sorted front-to-back after render
    beams: [], // animated commit energy beams
    particles: [], // ambient & impact particles
    contributorAngles: new Map(),
    maxChurnRef: 10,
  };

  const SPEEDS = [1, 2, 5, 10];
  const WORLD_CENTER = 500;

  // ---------- Color Utilities ----------
  function hexToRgb(hex) {
    const clean = (hex || "#00f0ff").replace("#", "");
    const num = parseInt(clean.length === 3
      ? clean.split("").map((c) => c + c).join("")
      : clean, 16);
    return { r: (num >> 16) & 255, g: (num >> 8) & 255, b: num & 255 };
  }

  function shadeHex(hex, factor, alpha = 1) {
    const { r, g, b } = hexToRgb(hex);
    const rr = Math.max(0, Math.min(255, Math.round(r * factor)));
    const gg = Math.max(0, Math.min(255, Math.round(g * factor)));
    const bb = Math.max(0, Math.min(255, Math.round(b * factor)));
    return `rgba(${rr}, ${gg}, ${bb}, ${alpha})`;
  }

  function lerpColor(hexA, hexB, t) {
    const a = hexToRgb(hexA);
    const b = hexToRgb(hexB);
    const clamp = Math.max(0, Math.min(1, t));
    const r = Math.round(a.r + (b.r - a.r) * clamp);
    const g = Math.round(a.g + (b.g - a.g) * clamp);
    const bl = Math.round(a.b + (b.b - a.b) * clamp);
    return `#${((1 << 24) + (r << 16) + (g << 8) + bl).toString(16).slice(1)}`;
  }

  // ---------- Projection ----------
  function projectWorld(wx, wy, wz = 0) {
    const dx = wx - WORLD_CENTER;
    const dy = wy - WORLD_CENTER;
    const cos = Math.cos(state.cam.angle);
    const sin = Math.sin(state.cam.angle);
    const rx = dx * cos - dy * sin;
    const ry = dx * sin + dy * cos;

    const screenX = canvas.clientWidth / 2 + state.cam.x + rx * state.cam.zoom;
    const screenY = canvas.clientHeight / 2 + state.cam.y + (ry * state.cam.tilt - wz) * state.cam.zoom;
    return { x: screenX, y: screenY, depth: ry };
  }

  // ---------- Model Loading & Timeline Reconstruction ----------
  async function loadRepository(pathOverride = "") {
    showToast("Analyzing repository history...");
    try {
      const qs = pathOverride ? `?path=${encodeURIComponent(pathOverride)}` : "";
      const res = await fetch(`/api/analyze${qs}`);
      const data = await res.json();
      if (!res.ok) {
        throw new Error(data.error || "Failed to analyze repository");
      }
      applyModel(data, false);
      hideToast();
    } catch (err) {
      showToast(err.message || "Error loading repository", 4000);
    }
  }

  function applyModel(model, isSnapshot) {
    state.model = model;
    state.selectedId = null;
    state.hoveredId = null;
    state.beams = [];
    state.particles = [];
    state.playing = false;
    updatePlayButton();

    const modeBadge = document.getElementById("mode-badge");
    modeBadge.textContent = isSnapshot ? "SNAPSHOT" : "STUDIO";
    if (isSnapshot) {
      document.getElementById("repo-loader").classList.add("hidden");
      document.getElementById("export-btn").classList.add("hidden");
    }

    const repo = model.repo || {};
    document.getElementById("repo-meta").textContent = `${repo.name || "repo"} · ${repo.branch || "HEAD"}`;
    const pathInput = document.getElementById("repo-path-input");
    if (pathInput && repo.path) pathInput.value = repo.path;

    // Populate nearby repos dropdown
    const nearbySel = document.getElementById("nearby-select");
    if (nearbySel && Array.isArray(model.nearby_repos)) {
      nearbySel.innerHTML = '<option value="">Nearby repos...</option>';
      for (const item of model.nearby_repos) {
        const opt = document.createElement("option");
        opt.value = item.path;
        opt.textContent = item.name;
        if (item.path === repo.path) opt.selected = true;
        nearbySel.appendChild(opt);
      }
    }

    // Contributor angles around city perimeter
    state.contributorAngles.clear();
    const contribs = model.contributors || [];
    contribs.forEach((c, idx) => {
      state.contributorAngles.set(c.id, (idx / Math.max(1, contribs.length)) * Math.PI * 2);
    });

    // Initialize runtime state per building
    state.maxChurnRef = Math.max(20, ...((model.buildings || []).map((b) => b.total_churn || 0)));
    state.buildingRuntime = (model.buildings || []).map((b) => ({
      id: b.id,
      exists: false,
      loc: 0,
      churn: 0,
      touches: 0,
      lastCommitIdx: -1,
      lastAuthorId: b.primary_author_id,
      targetHeight: 0,
      animHeight: 0,
      pulse: 0,
    }));

    const totalCommits = (model.commits || []).length;
    const slider = document.getElementById("commit-slider");
    slider.max = Math.max(0, totalCommits - 1);
    const startIdx = Math.max(0, totalCommits - 1);
    slider.value = String(startIdx);

    populateStaticPanels(model);
    jumpToCommit(startIdx, false);
    resetCamera();
  }

  function jumpToCommit(targetIdx, emitEffects = false) {
    const commits = state.model?.commits || [];
    if (commits.length === 0) {
      updateCommitBanner(null, 0, 0);
      return;
    }
    const clamped = Math.max(0, Math.min(commits.length - 1, targetIdx));
    const prevIdx = state.commitIndex;
    state.commitIndex = clamped;

    // Reset runtime and replay up to clamped (fast O(events) even for 800 commits)
    for (const rt of state.buildingRuntime) {
      rt.exists = false;
      rt.loc = 0;
      rt.churn = 0;
      rt.touches = 0;
      rt.lastCommitIdx = -1;
      rt.targetHeight = 0;
      if (emitEffects && clamped === prevIdx + 1) {
        // preserve smooth animHeight when stepping forward 1 commit
      } else {
        rt.pulse = 0;
      }
    }

    for (let i = 0; i <= clamped; i++) {
      const c = commits[i];
      for (const ev of c.events) {
        const rt = state.buildingRuntime[ev.building_id];
        if (!rt) continue;
        if (ev.action === "delete") {
          rt.exists = false;
          rt.loc = 0;
          rt.targetHeight = 0;
        } else {
          rt.exists = true;
          rt.loc = ev.loc_after;
          rt.churn = ev.churn_total;
          rt.touches = ev.touches_total;
          rt.lastCommitIdx = i;
          rt.lastAuthorId = c.author_id;
          rt.targetHeight = computeTowerHeight(rt.loc, rt.touches);
        }
      }
    }

    // Emit visual beams/pulses for the newly arrived commit
    const activeCommit = commits[clamped];
    if (emitEffects && activeCommit) {
      triggerCommitEffects(activeCommit);
    }

    const slider = document.getElementById("commit-slider");
    slider.value = String(clamped);
    updateCommitBanner(activeCommit, clamped + 1, commits.length);
    if (state.selectedId !== null) {
      renderInspector(state.selectedId);
    }
  }

  function computeTowerHeight(loc, touches) {
    const base = 12 + Math.sqrt(Math.max(1, loc)) * 4.8 + Math.log1p(touches) * 6.5;
    return Math.min(230, base);
  }

  function triggerCommitEffects(commit) {
    const author = findContributor(commit.author_id);
    const color = author?.color || "#00f0ff";
    const angle = state.contributorAngles.get(commit.author_id) ?? 0;
    const originX = WORLD_CENTER + Math.cos(angle) * 620;
    const originY = WORLD_CENTER + Math.sin(angle) * 620;

    for (const ev of commit.events.slice(0, 24)) {
      const b = state.model.buildings[ev.building_id];
      const rt = state.buildingRuntime[ev.building_id];
      if (!b || !rt) continue;
      rt.pulse = 1.0;

      const cx = b.plot.x + b.plot.w / 2;
      const cy = b.plot.y + b.plot.h / 2;
      state.beams.push({
        ox: originX,
        oy: originY,
        oz: 185,
        tx: cx,
        ty: cy,
        tz: rt.targetHeight,
        color,
        life: 1.0,
      });

      for (let p = 0; p < 3; p++) {
        state.particles.push({
          x: cx + (Math.random() - 0.5) * b.plot.w * 0.5,
          y: cy + (Math.random() - 0.5) * b.plot.h * 0.5,
          z: rt.targetHeight,
          vz: 0.9 + Math.random() * 1.4,
          color,
          life: 1.0,
        });
      }
    }
  }

  function findContributor(authorId) {
    return (state.model?.contributors || []).find((c) => c.id === authorId);
  }

  // ---------- UI Panels ----------
  function populateStaticPanels(model) {
    const s = model.summary || {};
    const score = s.health_score ?? 50;
    document.getElementById("health-score").textContent = String(score);
    const circumference = 207.3;
    const offset = circumference * (1 - score / 100);
    const circle = document.getElementById("health-circle");
    circle.style.strokeDashoffset = String(offset);
    circle.style.stroke = score >= 75 ? "#10b981" : score >= 55 ? "#00f0ff" : "#f59e0b";

    document.getElementById("stat-bus").textContent = `${s.bus_factor || 0} dev(s)`;
    document.getElementById("stat-files").textContent = `${s.active_files || 0}`;
    document.getElementById("stat-loc").textContent = `${(s.current_loc || 0).toLocaleString()}`;
    document.getElementById("stat-tests-docs").textContent = `${s.test_files || 0} / ${s.docs_files || 0}`;

    document.getElementById("kpi-commits").textContent = String(s.total_commits || 0);
    document.getElementById("kpi-span").textContent = `${s.span_days || 0}d`;
    document.getElementById("kpi-ins").textContent = `+${(s.total_insertions || 0).toLocaleString()}`;
    document.getElementById("kpi-del").textContent = `-${(s.total_deletions || 0).toLocaleString()}`;

    // Languages
    const langWrap = document.getElementById("language-bars");
    langWrap.innerHTML = "";
    const langs = (model.rhythm?.languages || []).slice(0, 6);
    const maxLangLoc = Math.max(1, ...langs.map((l) => l.loc));
    for (const l of langs) {
      const pct = Math.max(6, Math.round((l.loc / maxLangLoc) * 100));
      const row = document.createElement("div");
      row.className = "bar-item";
      row.innerHTML = `
        <div class="bar-head"><span>${escapeHtml(l.language)}</span><span>${l.files}f · ${l.loc} LOC</span></div>
        <div class="bar-track"><div class="bar-fill" style="width:${pct}%;background:${l.color}"></div></div>
      `;
      langWrap.appendChild(row);
    }

    // Rhythm 24h chart
    const rhythmWrap = document.getElementById("rhythm-chart");
    rhythmWrap.innerHTML = "";
    const hours = model.rhythm?.hours || new Array(24).fill(0);
    const maxHr = Math.max(1, ...hours);
    hours.forEach((cnt, hr) => {
      const bar = document.createElement("div");
      bar.className = "rhythm-bar";
      bar.style.height = `${Math.max(5, Math.round((cnt / maxHr) * 100))}%`;
      bar.title = `${String(hr).padStart(2, "0")}:00 UTC — ${cnt} commit(s)`;
      rhythmWrap.appendChild(bar);
    });

    // Hotspots
    const hotWrap = document.getElementById("hotspot-list");
    hotWrap.innerHTML = "";
    for (const h of model.hotspots || []) {
      const item = document.createElement("div");
      item.className = "ranked-item";
      item.innerHTML = `
        <div class="ranked-main">
          <div class="ranked-title">${escapeHtml(h.name)}</div>
          <div class="ranked-sub">${escapeHtml(h.path)} · ${h.touches} touches</div>
        </div>
        <div class="ranked-badge">${Math.round(h.hotspot_score)}</div>
      `;
      item.addEventListener("click", () => focusBuilding(h.building_id));
      hotWrap.appendChild(item);
    }

    // Contributors
    const authWrap = document.getElementById("author-list");
    authWrap.innerHTML = "";
    for (const c of model.contributors || []) {
      const item = document.createElement("div");
      item.className = "ranked-item";
      item.innerHTML = `
        <div class="ranked-main">
          <div class="ranked-title" style="color:${c.color}">● ${escapeHtml(c.name)}</div>
          <div class="ranked-sub">+${c.insertions} / -${c.deletions} lines</div>
        </div>
        <div class="ranked-badge" style="color:${c.color}">${c.commits}c</div>
      `;
      authWrap.appendChild(item);
    }
  }

  function updateCommitBanner(commit, currentNum, total) {
    document.getElementById("commit-counter").textContent = `${currentNum} / ${total}`;
    if (!commit) {
      document.getElementById("commit-hash").textContent = "-------";
      document.getElementById("commit-author").textContent = "Empty repository";
      document.getElementById("commit-date").textContent = "";
      document.getElementById("commit-subject").textContent = "Make a commit to grow your city.";
      return;
    }
    const author = findContributor(commit.author_id);
    const color = author?.color || "#00f0ff";
    document.getElementById("commit-hash").textContent = commit.short_hash;
    document.getElementById("commit-author-dot").style.background = color;
    document.getElementById("commit-author").textContent = commit.author_name;
    document.getElementById("commit-date").textContent = commit.iso_date;
    document.getElementById("commit-ins").textContent = `+${commit.insertions}`;
    document.getElementById("commit-del").textContent = `-${commit.deletions}`;
    document.getElementById("commit-subject").textContent = commit.subject;
  }

  function renderInspector(buildingId) {
    const b = state.model?.buildings?.[buildingId];
    const rt = state.buildingRuntime?.[buildingId];
    if (!b || !rt) return;

    document.getElementById("inspector-empty").classList.add("hidden");
    document.getElementById("inspector-content").classList.remove("hidden");

    document.getElementById("insp-lang").textContent = b.language;
    document.getElementById("insp-cat").textContent = b.category;
    document.getElementById("insp-name").textContent = b.name;
    document.getElementById("insp-path").textContent = b.path;
    document.getElementById("insp-loc").textContent = String(rt.exists ? rt.loc : 0);
    document.getElementById("insp-peak").textContent = String(b.peak_loc);
    document.getElementById("insp-churn").textContent = String(rt.churn);
    document.getElementById("insp-touches").textContent = String(rt.touches);
    document.getElementById("insp-hotspot").textContent = String(b.hotspot_score);

    const auth = findContributor(rt.lastAuthorId ?? b.primary_author_id);
    document.getElementById("insp-author").textContent = auth ? auth.name : "Unknown";

    const coupWrap = document.getElementById("insp-couplings");
    coupWrap.innerHTML = "";
    const links = (state.model.couplings || []).filter(
      (c) => c.source_id === buildingId || c.target_id === buildingId
    );
    if (links.length === 0) {
      coupWrap.innerHTML = '<div class="muted-hint">No strong co-change couplings detected.</div>';
      return;
    }
    for (const link of links.slice(0, 8)) {
      const otherId = link.source_id === buildingId ? link.target_id : link.source_id;
      const other = state.model.buildings[otherId];
      if (!other) continue;
      const item = document.createElement("div");
      item.className = "ranked-item";
      item.innerHTML = `
        <div class="ranked-main">
          <div class="ranked-title">${escapeHtml(other.name)}</div>
          <div class="ranked-sub">${escapeHtml(other.path)}</div>
        </div>
        <div class="ranked-badge">${link.count}x</div>
      `;
      item.addEventListener("click", () => focusBuilding(otherId));
      coupWrap.appendChild(item);
    }
  }

  function focusBuilding(buildingId) {
    const b = state.model?.buildings?.[buildingId];
    if (!b) return;
    state.selectedId = buildingId;
    const cx = b.plot.x + b.plot.w / 2;
    const cy = b.plot.y + b.plot.h / 2;
    const dx = cx - WORLD_CENTER;
    const dy = cy - WORLD_CENTER;
    const cos = Math.cos(state.cam.angle);
    const sin = Math.sin(state.cam.angle);
    const rx = dx * cos - dy * sin;
    const ry = dx * sin + dy * cos;
    state.cam.x = -rx * state.cam.zoom;
    state.cam.y = -ry * state.cam.tilt * state.cam.zoom + 40;
    activateTab("inspector");
    renderInspector(buildingId);
  }

  function activateTab(tabName) {
    document.querySelectorAll(".tab-btn").forEach((btn) => {
      btn.classList.toggle("active", btn.dataset.tab === tabName);
    });
    document.querySelectorAll(".tab-pane").forEach((pane) => {
      pane.classList.toggle("active", pane.id === `tab-${tabName}`);
    });
  }

  // ---------- 2.5D Isometric Rendering ----------
  function getBuildingColor(b, rt) {
    if (!rt.exists) return "#1e293b";
    if (state.lens === "language") return b.lang_color || "#00f0ff";
    if (state.lens === "author") {
      const auth = findContributor(rt.lastAuthorId ?? b.primary_author_id);
      return auth?.color || "#00f0ff";
    }
    if (state.lens === "hotspot") {
      const ratio = Math.min(1, rt.churn / Math.max(15, state.maxChurnRef * 0.6));
      return ratio < 0.5
        ? lerpColor("#0ea5e9", "#f59e0b", ratio * 2)
        : lerpColor("#f59e0b", "#ff2e63", (ratio - 0.5) * 2);
    }
    // recency
    const age = Math.max(0, state.commitIndex - rt.lastCommitIdx);
    const total = Math.max(1, (state.model?.commits || []).length);
    const freshness = Math.max(0, 1 - age / Math.max(8, total * 0.45));
    return lerpColor("#334155", "#00f0ff", freshness);
  }

  function drawScene(now) {
    const dpr = window.devicePixelRatio || 1;
    const w = canvas.clientWidth;
    const h = canvas.clientHeight;
    if (canvas.width !== Math.floor(w * dpr) || canvas.height !== Math.floor(h * dpr)) {
      canvas.width = Math.floor(w * dpr);
      canvas.height = Math.floor(h * dpr);
    }
    ctx.setTransform(dpr, 0, 0, dpr, 0, 0);
    ctx.clearRect(0, 0, w, h);

    if (!state.model) {
      requestAnimationFrame(drawScene);
      return;
    }

    // Playback stepping
    if (state.playing && state.model.commits.length > 0) {
      const intervalMs = 950 / state.speed;
      if (now - state.lastStepAt >= intervalMs) {
        state.lastStepAt = now;
        if (state.commitIndex < state.model.commits.length - 1) {
          jumpToCommit(state.commitIndex + 1, true);
        } else {
          state.playing = false;
          updatePlayButton();
        }
      }
    }

    // Smoothly animate building heights & pulses
    for (const rt of state.buildingRuntime) {
      rt.animHeight += (rt.targetHeight - rt.animHeight) * 0.18;
      if (rt.pulse > 0.005) rt.pulse *= 0.92;
      else rt.pulse = 0;
    }

    // Draw base city platform & subtle ground grid
    drawGroundGrid();
    drawDistricts();
    drawBuildings();
    drawSkybridges(now);
    drawContributorConstellation(now);
    drawBeamsAndParticles();

    requestAnimationFrame(drawScene);
  }

  function drawGroundGrid() {
    const corners = [
      projectWorld(-20, -20, 0),
      projectWorld(1020, -20, 0),
      projectWorld(1020, 1020, 0),
      projectWorld(-20, 1020, 0),
    ];

    ctx.beginPath();
    corners.forEach((p, i) => (i === 0 ? ctx.moveTo(p.x, p.y) : ctx.lineTo(p.x, p.y)));
    ctx.closePath();
    ctx.fillStyle = "rgba(8, 13, 27, 0.88)";
    ctx.fill();
    ctx.strokeStyle = "rgba(0, 240, 255, 0.25)";
    ctx.lineWidth = 1.5;
    ctx.stroke();

    ctx.strokeStyle = "rgba(56, 189, 248, 0.07)";
    ctx.lineWidth = 1;
    for (let g = 100; g < 1000; g += 100) {
      const a = projectWorld(g, 0, 0);
      const b = projectWorld(g, 1000, 0);
      ctx.beginPath();
      ctx.moveTo(a.x, a.y);
      ctx.lineTo(b.x, b.y);
      ctx.stroke();

      const c = projectWorld(0, g, 0);
      const d = projectWorld(1000, g, 0);
      ctx.beginPath();
      ctx.moveTo(c.x, c.y);
      ctx.lineTo(d.x, d.y);
      ctx.stroke();
    }
  }

  function drawDistricts() {
    const districts = state.model.districts || [];
    for (const d of districts) {
      if (d.depth > 2) continue;
      const pts = [
        projectWorld(d.x, d.y, 0),
        projectWorld(d.x + d.w, d.y, 0),
        projectWorld(d.x + d.w, d.y + d.h, 0),
        projectWorld(d.x, d.y + d.h, 0),
      ];
      ctx.beginPath();
      pts.forEach((p, idx) => (idx === 0 ? ctx.moveTo(p.x, p.y) : ctx.lineTo(p.x, p.y)));
      ctx.closePath();
      ctx.fillStyle = d.depth === 1 ? "rgba(15, 23, 42, 0.55)" : "rgba(30, 41, 59, 0.35)";
      ctx.fill();
      ctx.strokeStyle = d.depth === 1 ? "rgba(0, 240, 255, 0.22)" : "rgba(148, 163, 184, 0.16)";
      ctx.lineWidth = d.depth === 1 ? 1.2 : 0.8;
      ctx.stroke();

      if (d.depth === 1 && d.w * state.cam.zoom > 55) {
        const labelPos = projectWorld(d.x + 8, d.y + 14, 0);
        ctx.fillStyle = "rgba(148, 163, 184, 0.78)";
        ctx.font = "600 10px monospace";
        ctx.fillText(d.name.toUpperCase(), labelPos.x, labelPos.y);
      }
    }
  }

  function drawBuildings() {
    const buildings = state.model.buildings || [];
    const items = [];
    for (let i = 0; i < buildings.length; i++) {
      const b = buildings[i];
      const rt = state.buildingRuntime[i];
      const cx = b.plot.x + b.plot.w / 2;
      const cy = b.plot.y + b.plot.h / 2;
      const centerProj = projectWorld(cx, cy, 0);
      items.push({ b, rt, depth: centerProj.depth });
    }

    items.sort((a, b) => a.depth - b.depth);
    const hitList = [];

    for (const { b, rt } of items) {
      const x0 = b.plot.x;
      const y0 = b.plot.y;
      const x1 = b.plot.x + b.plot.w;
      const y1 = b.plot.y + b.plot.h;

      if (!rt.exists && rt.animHeight < 1.5) {
        // Subtle blueprint plot
        const p0 = projectWorld(x0, y0, 0);
        const p1 = projectWorld(x1, y0, 0);
        const p2 = projectWorld(x1, y1, 0);
        const p3 = projectWorld(x0, y1, 0);
        ctx.beginPath();
        ctx.moveTo(p0.x, p0.y);
        ctx.lineTo(p1.x, p1.y);
        ctx.lineTo(p2.x, p2.y);
        ctx.lineTo(p3.x, p3.y);
        ctx.closePath();
        ctx.strokeStyle = "rgba(51, 65, 85, 0.35)";
        ctx.lineWidth = 0.7;
        ctx.stroke();
        continue;
      }

      const h = Math.max(4, rt.animHeight);
      const baseColor = getBuildingColor(b, rt);
      const isSelected = state.selectedId === b.id;
      const isHovered = state.hoveredId === b.id;
      const boost = isSelected ? 1.25 : isHovered ? 1.15 : 1 + rt.pulse * 0.4;

      const cornersB = [
        projectWorld(x0, y0, 0),
        projectWorld(x1, y0, 0),
        projectWorld(x1, y1, 0),
        projectWorld(x0, y1, 0),
      ];
      const cornersT = [
        projectWorld(x0, y0, h),
        projectWorld(x1, y0, h),
        projectWorld(x1, y1, h),
        projectWorld(x0, y1, h),
      ];

      // Determine the two visible vertical faces (those whose base midpoint is closer to viewer / higher depth)
      const faces = [];
      for (let e = 0; e < 4; e++) {
        const next = (e + 1) % 4;
        const midDepth = (cornersB[e].depth + cornersB[next].depth) / 2;
        faces.push({ e, next, midDepth });
      }
      faces.sort((a, b) => a.midDepth - b.midDepth);
      const visibleFaces = faces.slice(2); // front two faces

      visibleFaces.forEach((f, idx) => {
        const shade = idx === 0 ? 0.56 : 0.76;
        ctx.beginPath();
        ctx.moveTo(cornersB[f.e].x, cornersB[f.e].y);
        ctx.lineTo(cornersB[f.next].x, cornersB[f.next].y);
        ctx.lineTo(cornersT[f.next].x, cornersT[f.next].y);
        ctx.lineTo(cornersT[f.e].x, cornersT[f.e].y);
        ctx.closePath();
        ctx.fillStyle = shadeHex(baseColor, shade * boost, 0.94);
        ctx.fill();
        ctx.strokeStyle = shadeHex(baseColor, 0.35, 0.65);
        ctx.lineWidth = 0.7;
        ctx.stroke();
      });

      // Roof polygon
      ctx.beginPath();
      cornersT.forEach((p, idx) => (idx === 0 ? ctx.moveTo(p.x, p.y) : ctx.lineTo(p.x, p.y)));
      ctx.closePath();
      ctx.fillStyle = shadeHex(baseColor, 1.08 * boost, 0.98);
      ctx.fill();
      ctx.strokeStyle = isSelected || isHovered ? "#ffffff" : shadeHex(baseColor, 1.4, 0.75);
      ctx.lineWidth = isSelected ? 2 : isHovered ? 1.4 : 0.8;
      ctx.stroke();

      // Pulse glow spire on active / selected towers
      if (rt.pulse > 0.08 || isSelected) {
        const roofCenter = projectWorld((x0 + x1) / 2, (y0 + y1) / 2, h);
        const spireTop = projectWorld((x0 + x1) / 2, (y0 + y1) / 2, h + 18 + rt.pulse * 22);
        ctx.beginPath();
        ctx.moveTo(roofCenter.x, roofCenter.y);
        ctx.lineTo(spireTop.x, spireTop.y);
        ctx.strokeStyle = isSelected ? "#ffffff" : baseColor;
        ctx.lineWidth = 1.6;
        ctx.stroke();

        ctx.beginPath();
        ctx.arc(spireTop.x, spireTop.y, 2.5 + rt.pulse * 3, 0, Math.PI * 2);
        ctx.fillStyle = isSelected ? "#ffffff" : baseColor;
        ctx.fill();
      }

      // Compute screen bounding box for fast accurate front-to-back picking
      const allPts = [...cornersB, ...cornersT];
      let minX = Infinity, maxX = -Infinity, minY = Infinity, maxY = -Infinity;
      for (const p of allPts) {
        if (p.x < minX) minX = p.x;
        if (p.x > maxX) maxX = p.x;
        if (p.y < minY) minY = p.y;
        if (p.y > maxY) maxY = p.y;
      }
      hitList.push({ id: b.id, minX, maxX, minY, maxY, roof: cornersT });
    }

    state.hitRegions = hitList.reverse();
  }

  function drawSkybridges(now) {
    if (state.selectedId === null) return;
    const links = (state.model.couplings || []).filter(
      (c) => c.source_id === state.selectedId || c.target_id === state.selectedId
    );
    const selB = state.model.buildings[state.selectedId];
    const selRt = state.buildingRuntime[state.selectedId];
    if (!selB || !selRt) return;

    const sx = selB.plot.x + selB.plot.w / 2;
    const sy = selB.plot.y + selB.plot.h / 2;
    const startP = projectWorld(sx, sy, selRt.animHeight);

    for (const link of links.slice(0, 10)) {
      const otherId = link.source_id === state.selectedId ? link.target_id : link.source_id;
      const ob = state.model.buildings[otherId];
      const ort = state.buildingRuntime[otherId];
      if (!ob || !ort || !ort.exists) continue;

      const tx = ob.plot.x + ob.plot.w / 2;
      const ty = ob.plot.y + ob.plot.h / 2;
      const endP = projectWorld(tx, ty, ort.animHeight);
      const midP = projectWorld((sx + tx) / 2, (sy + ty) / 2, Math.max(selRt.animHeight, ort.animHeight) + 95);

      ctx.beginPath();
      ctx.moveTo(startP.x, startP.y);
      ctx.quadraticCurveTo(midP.x, midP.y, endP.x, endP.y);
      ctx.strokeStyle = `rgba(0, 240, 255, ${0.42 + 0.25 * Math.sin(now * 0.005)})`;
      ctx.lineWidth = Math.min(3.5, 1 + link.count * 0.35);
      ctx.setLineDash([6, 4]);
      ctx.stroke();
      ctx.setLineDash([]);
    }
  }

  function drawContributorConstellation(now) {
    const contribs = (state.model.contributors || []).slice(0, 12);
    for (const c of contribs) {
      const angle = (state.contributorAngles.get(c.id) ?? 0) + now * 0.00004;
      const wx = WORLD_CENTER + Math.cos(angle) * 620;
      const wy = WORLD_CENTER + Math.sin(angle) * 620;
      const p = projectWorld(wx, wy, 185);

      ctx.beginPath();
      ctx.arc(p.x, p.y, 10, 0, Math.PI * 2);
      ctx.fillStyle = shadeHex(c.color, 1, 0.16);
      ctx.fill();

      ctx.beginPath();
      ctx.arc(p.x, p.y, 4.5, 0, Math.PI * 2);
      ctx.fillStyle = c.color;
      ctx.fill();

      ctx.fillStyle = "rgba(226, 232, 240, 0.85)";
      ctx.font = "600 10px monospace";
      ctx.fillText(c.name.slice(0, 16), p.x + 9, p.y + 3);
    }
  }

  function drawBeamsAndParticles() {
    for (let i = state.beams.length - 1; i >= 0; i--) {
      const b = state.beams[i];
      b.life -= 0.035;
      if (b.life <= 0) {
        state.beams.splice(i, 1);
        continue;
      }
      const p1 = projectWorld(b.ox, b.oy, b.oz);
      const p2 = projectWorld(b.tx, b.ty, b.tz);
      ctx.beginPath();
      ctx.moveTo(p1.x, p1.y);
      ctx.lineTo(p2.x, p2.y);
      ctx.strokeStyle = shadeHex(b.color, 1.2, b.life * 0.8);
      ctx.lineWidth = 2.2 * b.life;
      ctx.stroke();
    }

    for (let i = state.particles.length - 1; i >= 0; i--) {
      const pt = state.particles[i];
      pt.z += pt.vz;
      pt.life -= 0.03;
      if (pt.life <= 0) {
        state.particles.splice(i, 1);
        continue;
      }
      const sp = projectWorld(pt.x, pt.y, pt.z);
      ctx.beginPath();
      ctx.arc(sp.x, sp.y, 2.5 * pt.life, 0, Math.PI * 2);
      ctx.fillStyle = shadeHex(pt.color, 1.3, pt.life);
      ctx.fill();
    }
  }

  // ---------- Input & Camera ----------
  function hitTest(clientX, clientY) {
    const rect = canvas.getBoundingClientRect();
    const mx = clientX - rect.left;
    const my = clientY - rect.top;
    for (const region of state.hitRegions) {
      if (mx >= region.minX && mx <= region.maxX && my >= region.minY && my <= region.maxY) {
        return region.id;
      }
    }
    return null;
  }

  function resetCamera() {
    state.cam.x = -60;
    state.cam.y = 35;
    state.cam.zoom = Math.min(1.05, Math.max(0.55, Math.min(window.innerWidth, window.innerHeight) / 1080));
    state.cam.angle = Math.PI / 4;
  }

  canvas.addEventListener("mousedown", (e) => {
    state.drag.active = true;
    state.drag.mode = e.shiftKey || e.button === 2 ? "rotate" : "pan";
    state.drag.startX = e.clientX;
    state.drag.startY = e.clientY;
    state.drag.camX = state.cam.x;
    state.drag.camY = state.cam.y;
    state.drag.camAngle = state.cam.angle;
    state.drag.moved = false;
  });

  window.addEventListener("mousemove", (e) => {
    if (state.drag.active) {
      const dx = e.clientX - state.drag.startX;
      const dy = e.clientY - state.drag.startY;
      if (Math.hypot(dx, dy) > 4) state.drag.moved = true;
      if (state.drag.mode === "rotate") {
        state.cam.angle = state.drag.camAngle + dx * 0.008;
      } else {
        state.cam.x = state.drag.camX + dx;
        state.cam.y = state.drag.camY + dy;
      }
      return;
    }

    const hitId = hitTest(e.clientX, e.clientY);
    state.hoveredId = hitId;
    const tip = document.getElementById("hover-tooltip");
    if (hitId !== null && state.model) {
      const b = state.model.buildings[hitId];
      const rt = state.buildingRuntime[hitId];
      tip.innerHTML = `
        <strong>${escapeHtml(b.name)}</strong><br/>
        <span style="color:#94a3b8;font-family:monospace;font-size:11px">${escapeHtml(b.path)}</span><br/>
        <span>${b.language} · ${rt.loc} LOC · ${rt.touches} touches</span>
      `;
      tip.style.left = `${Math.min(window.innerWidth - 290, e.clientX + 14)}px`;
      tip.style.top = `${Math.max(76, e.clientY - 12)}px`;
      tip.classList.remove("hidden");
    } else {
      tip.classList.add("hidden");
    }
  });

  window.addEventListener("mouseup", (e) => {
    if (!state.drag.active) return;
    const wasClick = !state.drag.moved;
    state.drag.active = false;
    if (wasClick) {
      const hitId = hitTest(e.clientX, e.clientY);
      state.selectedId = hitId;
      if (hitId !== null) {
        activateTab("inspector");
        renderInspector(hitId);
      }
    }
  });

  canvas.addEventListener("contextmenu", (e) => e.preventDefault());

  canvas.addEventListener("wheel", (e) => {
    e.preventDefault();
    const factor = e.deltaY < 0 ? 1.1 : 0.91;
    state.cam.zoom = Math.max(0.28, Math.min(3.5, state.cam.zoom * factor));
  }, { passive: false });

  // ---------- Controls Wiring ----------
  function updatePlayButton() {
    const btn = document.getElementById("btn-play");
    btn.textContent = state.playing ? "⏸ Pause" : "▶ Play";
  }

  document.getElementById("btn-play").addEventListener("click", () => {
    const total = (state.model?.commits || []).length;
    if (total === 0) return;
    if (!state.playing && state.commitIndex >= total - 1) {
      jumpToCommit(0, true);
    }
    state.playing = !state.playing;
    state.lastStepAt = performance.now();
    updatePlayButton();
  });

  document.getElementById("btn-start").addEventListener("click", () => {
    state.playing = false;
    updatePlayButton();
    jumpToCommit(0, true);
  });

  document.getElementById("btn-end").addEventListener("click", () => {
    state.playing = false;
    updatePlayButton();
    const total = (state.model?.commits || []).length;
    jumpToCommit(Math.max(0, total - 1), false);
  });

  document.getElementById("btn-prev").addEventListener("click", () => {
    state.playing = false;
    updatePlayButton();
    jumpToCommit(state.commitIndex - 1, false);
  });

  document.getElementById("btn-next").addEventListener("click", () => {
    state.playing = false;
    updatePlayButton();
    jumpToCommit(state.commitIndex + 1, true);
  });

  document.getElementById("btn-speed").addEventListener("click", () => {
    const idx = (SPEEDS.indexOf(state.speed) + 1) % SPEEDS.length;
    state.speed = SPEEDS[idx];
    document.getElementById("btn-speed").textContent = `${state.speed}x`;
  });

  document.getElementById("commit-slider").addEventListener("input", (e) => {
    state.playing = false;
    updatePlayButton();
    jumpToCommit(Number(e.target.value), true);
  });

  document.querySelectorAll(".lens-btn").forEach((btn) => {
    btn.addEventListener("click", () => {
      state.lens = btn.dataset.lens;
      document.querySelectorAll(".lens-btn").forEach((b) => b.classList.toggle("active", b === btn));
    });
  });

  document.querySelectorAll(".tab-btn").forEach((btn) => {
    btn.addEventListener("click", () => activateTab(btn.dataset.tab));
  });

  document.getElementById("rotate-left-btn").addEventListener("click", () => {
    state.cam.angle -= Math.PI / 8;
  });
  document.getElementById("rotate-right-btn").addEventListener("click", () => {
    state.cam.angle += Math.PI / 8;
  });
  document.getElementById("reset-cam-btn").addEventListener("click", resetCamera);

  document.getElementById("toggle-drawer-btn").addEventListener("click", () => {
    document.getElementById("telemetry-drawer").classList.toggle("collapsed");
  });

  document.getElementById("load-repo-btn").addEventListener("click", () => {
    const val = document.getElementById("repo-path-input").value.trim();
    if (val) loadRepository(val);
  });

  document.getElementById("repo-path-input").addEventListener("keydown", (e) => {
    if (e.key === "Enter") {
      const val = e.target.value.trim();
      if (val) loadRepository(val);
    }
  });

  document.getElementById("nearby-select").addEventListener("change", (e) => {
    if (e.target.value) loadRepository(e.target.value);
  });

  document.getElementById("export-btn").addEventListener("click", () => {
    const repoPath = state.model?.repo?.path || "";
    const qs = repoPath ? `?path=${encodeURIComponent(repoPath)}` : "";
    window.location.href = `/api/export${qs}`;
  });

  window.addEventListener("keydown", (e) => {
    if (e.target.tagName === "INPUT" || e.target.tagName === "SELECT") return;
    if (e.code === "Space") {
      e.preventDefault();
      document.getElementById("btn-play").click();
    } else if (e.key === "ArrowLeft") {
      document.getElementById("btn-prev").click();
    } else if (e.key === "ArrowRight") {
      document.getElementById("btn-next").click();
    } else if (e.key === "q" || e.key === "Q") {
      state.cam.angle -= Math.PI / 8;
    } else if (e.key === "e" || e.key === "E") {
      state.cam.angle += Math.PI / 8;
    } else if (e.key === "r" || e.key === "R") {
      resetCamera();
    }
  });

  // ---------- Helpers ----------
  function showToast(msg, autoHideMs = 0) {
    const el = document.getElementById("status-toast");
    el.textContent = msg;
    el.classList.remove("hidden");
    if (autoHideMs > 0) setTimeout(hideToast, autoHideMs);
  }

  function hideToast() {
    document.getElementById("status-toast").classList.add("hidden");
  }

  function escapeHtml(text) {
    return String(text)
      .replace(/&/g, "&amp;")
      .replace(/</g, "&lt;")
      .replace(/>/g, "&gt;")
      .replace(/"/g, "&quot;");
  }

  // ---------- Bootstrap ----------
  const bootstrapEl = document.getElementById("chronogit-bootstrap");
  if (bootstrapEl && bootstrapEl.textContent.trim()) {
    try {
      const snapshotModel = JSON.parse(bootstrapEl.textContent);
      applyModel(snapshotModel, true);
    } catch (err) {
      showToast("Failed to parse embedded snapshot", 4000);
    }
  } else {
    loadRepository();
  }

  requestAnimationFrame(drawScene);
})();
