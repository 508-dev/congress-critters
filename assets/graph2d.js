/* Level of detail for the 2D relationship graph (g-cyto).
 *
 * A few hundred edges drawn at once turn the zoomed-out view into a solid
 * hairball, so while a big graph is zoomed out the edges are dropped from the
 * stylesheet and only the nodes (spread out by the fcose layout) are drawn.
 * Zooming in past LOD_ZOOM_IN times the whole-graph view brings them back.
 * Runs as a Dash clientside callback on the Cytoscape `extent` prop, so
 * panning/zooming never round-trips to the server, and the stylesheet is only
 * replaced when the state flips. */
(function () {
  window.dash_clientside = window.dash_clientside || {};

  // Zoomed out = less than this many times closer than the zoom at which the
  // whole graph fits the canvas (relative, so it works at any canvas size).
  const LOD_ZOOM_IN = 1.6;
  const LOD_ABS_ZOOM = 0.9;    // fallback absolute threshold if cytoscape isn't reachable
  const LOD_MIN_EDGES = 150;   // small graphs (e.g. a focused politician) always show edges
  // Every edge has a source, so this matches all edges; it's only spelled this
  // way so the rule can be told apart from the base "edge" rule and removed.
  const LOD_SELECTOR = "edge[source]";
  const LOD_RULE = { selector: LOD_SELECTOR, style: { display: "none" } };
  const NOTE = "Edges are hidden while this graph is zoomed out. Zoom in to see them.";

  function isZoomedOut(el, extent) {
    // cytoscape registers its instance on the container element as _cyreg.
    const cy = el && el._cyreg && el._cyreg.cy;
    if (cy) {
      const bb = cy.nodes().boundingBox();
      if (bb.w > 0 && bb.h > 0) {
        const fitZoom = Math.min(cy.width() / bb.w, cy.height() / bb.h);
        return cy.zoom() < LOD_ZOOM_IN * fitZoom;
      }
    }
    // extent is the visible area in model coordinates; zoom = pixels / model units.
    return !!(extent && el && extent.w > 0 && el.clientWidth / extent.w < LOD_ABS_ZOOM);
  }

  window.dash_clientside.graph2d = {
    lod: function (extent, lodValue, elements, stylesheet) {
      const noUpdate = window.dash_clientside.no_update;
      if (!stylesheet) return [noUpdate, noUpdate];

      const nEdges = (elements || []).filter((e) => e.data && e.data.source !== undefined).length;
      const el = document.getElementById("g-cyto");
      const hide = (lodValue || []).includes("lod") && nEdges > LOD_MIN_EDGES && isZoomedOut(el, extent);

      const hidden = stylesheet.some((r) => r.selector === LOD_SELECTOR);
      if (hide === hidden) return [noUpdate, noUpdate];
      if (hide) return [stylesheet.concat([LOD_RULE]), NOTE];
      return [stylesheet.filter((r) => r.selector !== LOD_SELECTOR), ""];
    },
  };
})();
