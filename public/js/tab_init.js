(function () {
  var raw = (window.location.hash || "").replace(/^#\/?/, "").trim().toLowerCase();
  var segs = raw ? raw.split("/") : [];
  var hashToTab = {
    summary: "ozet",
    ozet: "ozet",
    parts: "parcalar",
    parcalar: "parcalar",
    sets: "setler",
    setler: "setler",
    missing: "eksikler",
    eksikler: "eksikler",
    tracking: "takip",
    takip: "takip",
    reports: "raporlar",
    raporlar: "raporlar",
    ldraw: "ldraw",
    lists: "ayarlar",
    listeler: "ayarlar",
    settings: "ayarlar",
    ayarlar: "ayarlar",
  };
  var activeTab = hashToTab[segs[0]] || "ozet";
  var validSubs = { loans: 1, calendar: 1, removals: 1 };
  var activeSub = activeTab === "takip" && validSubs[segs[1]] ? segs[1] : "loans";
  document.querySelectorAll("#main-tabs .tab").forEach(function (el) {
    if (el.getAttribute("data-tab") === activeTab) el.classList.add("active");
  });
  var settingsBtn = document.getElementById("btn-open-settings");
  if (settingsBtn && activeTab === "ayarlar") settingsBtn.classList.add("active");
  var activePanel = document.getElementById("tab-" + activeTab);
  if (activePanel) activePanel.classList.add("active");
  document.querySelectorAll(".subtab").forEach(function (el) {
    if (el.getAttribute("data-subtab") === activeSub) el.classList.add("active");
  });
  var subPanel = document.getElementById("takip-" + activeSub + "-panel");
  if (subPanel) subPanel.classList.add("active");
})();
