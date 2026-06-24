(function () {
  var saved = localStorage.getItem("arcgis-ui-theme");
  if (!saved && localStorage.getItem("arcgis-theme") === "amber") saved = "hud-amber";
  if (!saved) saved = "classic";
  document.documentElement.dataset.uiTheme = saved === "classic" ? "classic" : "hud";
  if (saved === "hud-amber") document.documentElement.dataset.theme = "amber";
})();
