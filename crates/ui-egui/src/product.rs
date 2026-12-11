//! DubCraft Studio's product identity and the external services it may talk to.
//!
//! This application is built from the FilmCraft editor, which shipped with an update feed and a
//! set of community links owned by ArtCraft. DubCraft Studio must not use them: an update check
//! against `storytold/filmcraft` would offer the upstream installer, and a Help link would send
//! the user to a support channel for a different product.
//!
//! Every destination therefore starts as `None` below. The update machinery and the Help/About
//! link code stay compiled and ready; they are only driven when the matching field is filled in.
//! Add DubForge's own release repository (and, separately, its site, docs, issue tracker or chat)
//! when they exist — never a guessed address.

/// DubCraft Studio as the application, its window, its updater and its menus know it.
#[derive(Clone, Copy, Debug, PartialEq, Eq)]
pub struct Product {
    /// Machine name: package, binary stem and updater app id (`dubforge-studio`).
    pub id: &'static str,
    /// Display name in titles, menus and dialogs.
    pub name: &'static str,
    /// What it is for, in a few words.
    pub tagline: &'static str,
    /// Who publishes it, shown by the update prompt.
    pub developer: &'static str,
    /// GitHub `owner/repo` publishing DubCraft Studio releases. `None`: no update source, so no
    /// release is checked for at start or on request, and nothing is ever downloaded or launched.
    pub release_repo: Option<&'static str>,
    /// Ask for a newer release when the app starts. Only effective together with `release_repo`.
    pub check_at_start: bool,
    /// The project's own website, help pages, issue tracker and community space, when they exist.
    pub website: Option<&'static str>,
    pub docs: Option<&'static str>,
    pub issues: Option<&'static str>,
    pub community: Option<&'static str>,
}

/// DubForge draws one navigation row (`dubforge::navigation`): Home, the project, the workflow
/// pages, Export and, in Edit, the inline menu expander. FilmCraft's header strip — and the
/// Import / Edit / Export mode tabs in it — stays compiled for hosts that still use it, and is
/// drawn when this is false.
pub const SINGLE_NAV_ROW: bool = true;

/// The identity this build ships with. No DubForge destination is configured yet: the addresses
/// below are `None` on purpose, so nothing falls back to the inherited upstream services.
pub const PRODUCT: Product = Product {
    id: "dubforge-studio",
    name: "DubCraft Studio",
    tagline: "Dubbing-first video editing, timing and delivery",
    developer: "DubForge",
    release_repo: None,
    check_at_start: false,
    website: None,
    docs: None,
    issues: None,
    community: None,
};

impl Product {
    /// Whether a release source exists. Until it does, the updater must not be constructed: that
    /// also keeps any pins or outcome records left by the upstream build from being read.
    pub fn updates_configured(&self) -> bool {
        self.release_repo.is_some()
    }

    /// Whether the desktop app should check at start: both the source and the opt-in must exist.
    pub fn update_check_at_start(&self) -> bool {
        self.check_at_start && self.updates_configured()
    }

    /// Whether a command that needs an outside destination can do something in this build. The
    /// command stays in the table (shortcuts and the control channel still know it), but menus
    /// hide it instead of offering a dead link.
    pub fn command_available(&self, id: &str) -> bool {
        match id {
            // The inherited ArtCraft/FilmCraft destinations.
            "help.website" | "help.appPage" | "help.github" | "help.reportIssue" | "help.filmcraftHelp" => false,
            "app.checkForUpdates" => self.updates_configured(),
            _ => true,
        }
    }
}

#[cfg(test)]
mod tests {
    use super::*;

    /// This build must not reach the upstream FilmCraft release feed or support links.
    #[test]
    fn no_upstream_destination_is_configured() {
        assert!(!PRODUCT.updates_configured());
        assert!(!PRODUCT.update_check_at_start());
        assert_eq!(PRODUCT.release_repo, None);
        for endpoint in [PRODUCT.website, PRODUCT.docs, PRODUCT.issues, PRODUCT.community] {
            assert_eq!(endpoint, None);
        }
        assert!(!PRODUCT.command_available("app.checkForUpdates"));
        assert!(PRODUCT.command_available("app.about"));
    }

    /// The updater descriptor carries no repository while none is configured, so even the kept
    /// dialog code has no release source to build a URL from.
    #[cfg(not(target_arch = "wasm32"))]
    #[test]
    fn updater_descriptor_has_no_repository() {
        assert_eq!(crate::UPDATE_APP.repo, "");
        assert_eq!(crate::UPDATE_APP.name, "DubCraft Studio");
    }

    /// Configuring a source turns the check and its menu item back on.
    #[test]
    fn a_configured_source_enables_the_check() {
        let product = Product { release_repo: Some("dubforge/studio"), check_at_start: true, ..PRODUCT };
        assert!(product.updates_configured());
        assert!(product.update_check_at_start());
        assert!(product.command_available("app.checkForUpdates"));
    }
}
