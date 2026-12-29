class ModPackageConnector:
    def _connect_mod_package(self):
        # QML talks to modPackageBackend directly, so this only shows its messages.
        self.mod_package_bridge.toastRequested.connect(self.show_success_toast)
        self.mod_package_bridge.errorOccurred.connect(self.show_error_toast)
        self.mod_package_bridge.alertDialogRequested.connect(self.show_alert_dialog)
        self.mod_package_bridge.successDialogRequested.connect(self.show_success_dialog)
