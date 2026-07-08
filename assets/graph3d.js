/* Bridge between Dash and the vendored 3d-force-graph bundle (assets/3d-force-graph.min.js).
 *
 * Dash writes the subgraph into the g3-data Store; the clientside callback
 * below feeds it to a ForceGraph3D instance mounted in #g3-container.
 * Node/link clicks are pushed back to Dash via set_props on the g3-tapped
 * Store, which drives the server-side detail panel callback. */
(function () {
  window.dash_clientside = window.dash_clientside || {};

  let graph = null;
  let mountedEl = null;
  let needsFit = false;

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

  window.dash_clientside.graph3d = {
    update: function (data) {
      const el = document.getElementById("g3-container");
      if (!el || !data) return window.dash_clientside.no_update;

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
            if (needsFit) { needsFit = false; graph.zoomToFit(600); }
          });
        mountedEl = el;
      }

      // force-graph mutates its input (adds x/y/z, swaps link endpoints for
      // node refs), so never hand it Dash's Store object directly.
      needsFit = true;
      graph.graphData(structuredClone(data));
      return data.nodes.length + " nodes / " + data.links.length + " links";
    },
  };
})();
