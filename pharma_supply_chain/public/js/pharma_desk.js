// Pharma Supply Chain — Persistent quick-return button to Pharma Overview in Frappe Desk navbar

(function () {
	function mountPharmaHomeButton() {
		if (!window.frappe || !frappe.session || frappe.session.user === "Guest") {
			return;
		}
		if (document.getElementById("pharma-overview-home-btn")) {
			return;
		}
		const target =
			document.querySelector(".navbar .navbar-collapse .navbar-nav") ||
			document.querySelector(".navbar .container .navbar-nav") ||
			document.querySelector("header.navbar .navbar-nav");
		if (!target) {
			return;
		}

		const li = document.createElement("li");
		li.className = "nav-item d-flex align-items-center";
		li.style.marginRight = "8px";

		const btn = document.createElement("button");
		btn.id = "pharma-overview-home-btn";
		btn.type = "button";
		btn.className = "btn btn-xs pharma-home-btn";
		btn.title = __("Quay về Tổng quan Dược phẩm");
		btn.innerHTML = `<span>← ${__("Tổng quan Dược phẩm")}</span>`;
		btn.addEventListener("click", () => {
			if (frappe.set_route) {
				frappe.set_route("Workspaces", "Pharma Overview");
			} else {
				window.location.href = "/desk/pharma-overview";
			}
		});

		const portalBtn = document.createElement("a");
		portalBtn.href = "/pharma";
		portalBtn.className = "btn btn-xs pharma-home-btn";
		portalBtn.style.marginLeft = "6px";
		portalBtn.title = __("Mở giao diện ứng dụng Pharma Supply Chain mới (/pharma)");
		portalBtn.innerHTML = `<span>Mở Cổng /pharma ↗</span>`;

		li.appendChild(btn);
		li.appendChild(portalBtn);
		target.insertBefore(li, target.firstChild);
	}

	$(document).on("toolbar_setup", mountPharmaHomeButton);
	$(document).on("page-change", mountPharmaHomeButton);
	$(function () {
		setTimeout(mountPharmaHomeButton, 400);
	});
})();
