/* Bridge between Dash and the vendored 3d-force-graph bundle (assets/3d-force-graph.min.js).
 *
 * Dash writes the subgraph into the g3-data Store; the clientside callback
 * below feeds it to a ForceGraph3D instance mounted in #g3-container.
 * Node/link clicks are pushed back to Dash via set_props on the g3-tapped
 * Store, which drives the server-side detail panel callback.
 *
 * Big graphs are spread out by scaling the repulsion/link distance with the
 * node count, and (like the 2D tab) hide their links while the camera is
 * zoomed out, bringing them back as you fly in. */
(function () {
  window.dash_clientside = window.dash_clientside || {};

  let graph = null;
  let mountedEl = null;
  let needsFit = false;
  let lodOn = true;
  let linksShown = true;

  const LOD_MIN_LINKS = 150;  // small graphs always show their links
  // Zoomed out = camera further from the graph's centre than this many times
  // the graph's radius (zoomToFit lands at roughly 3x).
  const LOD_DISTANCE = 2.0;
  const NOTE = "Links are hidden while this graph is zoomed out. Scroll in to see them.";

  const NODE_KEYS = ["id", "label", "kind", "bioguide", "party", "state",
    "chamber", "committees", "company", "ticker", "sector", "industry"];
  const LINK_KEYS = ["etype", "etype_label", "weight_desc", "event_count",
    "first", "last", "cross_modality"];

  function pick(obj, keys) {
    const out = {};
    keys.forEach((k) => { if (obj[k] !== undefined) out[k] = obj[k]; });
    return out;
  }

  function tapped(type, payload) {
    window.dash_clientside.set_props("g3-tapped", { data: { type: type, data: payload } });
  }

  function zoomedOut() {
    const nodes = graph.graphData().nodes;
    if (!nodes.length || nodes[0].x === undefined) return false;
    let cx = 0, cy = 0, cz = 0;
    nodes.forEach((n) => { cx += n.x; cy += n.y; cz += n.z; });
    cx /= nodes.length; cy /= nodes.length; cz /= nodes.length;
    let r2 = 0;
    nodes.forEach((n) => {
      r2 = Math.max(r2, (n.x - cx) ** 2 + (n.y - cy) ** 2 + (n.z - cz) ** 2);
    });
    const cam = graph.camera().position;
    const d = Math.sqrt((cam.x - cx) ** 2 + (cam.y - cy) ** 2 + (cam.z - cz) ** 2);
    return d > LOD_DISTANCE * Math.sqrt(r2);
  }

  function applyLod() {
    if (!graph) return;
    const hide = lodOn && graph.graphData().links.length > LOD_MIN_LINKS && zoomedOut();
    if (hide === !linksShown) return;
    linksShown = !hide;
    graph.linkVisibility(linksShown);
    window.dash_clientside.set_props("g3-lod-note", { children: hide ? NOTE : "" });
  }

  let lodQueued = false;
  function queueLod() {
    if (lodQueued) return;
    lodQueued = true;
    requestAnimationFrame(() => { lodQueued = false; applyLod(); });
  }

  // Spread big graphs out: d3's defaults (charge -30, link distance 30) are
  // tuned for a few dozen nodes and pack a few hundred into a tight ball.
  function spreadForces(nNodes) {
    const k = Math.max(1, Math.sqrt(nNodes / 60));
    graph.d3Force("charge").strength(-60 * k).distanceMax(500 * k);
    graph.d3Force("link").distance(40 * Math.sqrt(k));
  }

  window.dash_clientside.graph3d = {
    update: function (data, lodValue) {
      const el = document.getElementById("g3-container");
      if (!el || !data) return window.dash_clientside.no_update;
      lodOn = (lodValue || []).includes("lod");

      const triggered = (window.dash_clientside.callback_context.triggered || []).map((t) => t.prop_id);
      const onlyLodChanged = graph && mountedEl === el && triggered.length > 0 &&
        triggered.every((p) => p.startsWith("g3-lod-cl"));
      if (onlyLodChanged) {
        applyLod();
        return window.dash_clientside.no_update;
      }

      // Switching tabs remounts the container div; rebuild on a fresh element.
      if (!graph || mountedEl !== el) {
        if (graph) { try { graph.pauseAnimation(); } catch (e) { /* noop */ } }
        el.innerHTML = "";
        graph = ForceGraph3D()(el)
          .width(el.clientWidth || 900)
          .height(el.clientHeight || 650)
          .backgroundColor("#0b0e1a")
          .nodeVal("size")
          .nodeColor("color")
          .nodeLabel("tooltip")
          .nodeOpacity(0.9)
          .linkColor("color")
          .linkWidth("width")
          .linkOpacity(0.45)
          .linkLabel((l) => l.etype_label + ": " + l.weight_desc)
          .onNodeClick((n) => tapped("node", pick(n, NODE_KEYS)))
          .onLinkClick((l) => tapped("edge", pick(l, LINK_KEYS)))
          // Stop the simulation by tick count, not wall-clock, so the
          // camera fit below lands promptly after the layout converges.
          .cooldownTicks(200)
          // Fit the camera once per data load, when the layout settles
          // (not on later engine restarts from node drags).
          .onEngineStop(() => {
            if (needsFit) {
              needsFit = false;
              graph.zoomToFit(600);
              setTimeout(applyLod, 700);  // the fit animates the camera without firing 'change'
            }
          });
        graph.controls().addEventListener("change", queueLod);
        mountedEl = el;
        linksShown = true;
      }

      // force-graph mutates its input (adds x/y/z, swaps link endpoints for
      // node refs), so never hand it Dash's Store object directly.
      needsFit = true;
      spreadForces(data.nodes.length);
      linksShown = true;
      graph.linkVisibility(true);
      window.dash_clientside.set_props("g3-lod-note", { children: "" });
      graph.graphData(structuredClone(data));
      return data.nodes.length + " nodes / " + data.links.length + " links";
    },
  };
})();
