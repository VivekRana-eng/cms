try {
    if (localStorage.getItem("f13_theme") === "dark") {
        document.documentElement.setAttribute("data-theme", "dark");
    }
} catch (e) {}
