using System;
using System.Diagnostics;
using System.IO;
using System.Linq;
using System.Threading;

using XXAR.Wizard;

namespace XXAR.Setup
{
    // The in-app updater's side of an install: wait for the app to let go of its files, then start it again.
    public static class UpdateHandoff
    {
        // The app's updater launches us and only then quits, so its files are still locked for a moment.
        private static readonly TimeSpan ShutdownGrace = TimeSpan.FromSeconds(60);
        private static readonly TimeSpan StartupGrace = TimeSpan.FromSeconds(60);

        public static void WaitForAppToClose(string installedRoot)
        {
            if (installedRoot == null) return;

            var launcher = InstallLocations.LauncherIn(installedRoot);
            var giveUpAt = DateTime.UtcNow + ShutdownGrace;
            if (!AppLock.IsRunning(launcher)) return;

            Journal.Info("waiting for XXAR to close");
            while (AppLock.IsRunning(launcher) && DateTime.UtcNow < giveUpAt)
                Thread.Sleep(500);

            // Still locked means the job below throws AppRunningException, which the caller logs.
            Journal.Info(AppLock.IsRunning(launcher) ? "XXAR is still running" : "XXAR closed");
        }

        // Returns once XXAR shows its window, which takes seconds: closing before then left the screen empty, as if it had not restarted.
        public static bool Relaunch(string root)
        {
            var payloadFolder = InstallLocations.PayloadFolderIn(root);
            var start = new ProcessStartInfo(InstallLocations.LauncherIn(root))
            {
                WorkingDirectory = payloadFolder,
                UseShellExecute = false,
            };

            // Our environment is the old app's: its PyInstaller variables would make the new one start as its child.
            foreach (var name in start.Environment.Keys.Where(IsFrozenAppVariable).ToList())
                start.Environment.Remove(name);
            if (start.Environment.TryGetValue("PATH", out var path))
                start.Environment["PATH"] = WithoutFolder(path, payloadFolder);

            try
            {
                var app = Process.Start(start);
                Journal.Info("restarted XXAR");

                var giveUpAt = DateTime.UtcNow + StartupGrace;
                while (!app.HasExited && DateTime.UtcNow < giveUpAt)
                {
                    if (app.MainWindowHandle != IntPtr.Zero) return true;
                    Thread.Sleep(200);
                    app.Refresh();
                }
                Journal.Info("XXAR did not open");
                return false;
            }
            catch (Exception ex)
            {
                Journal.Error("could not restart XXAR", ex);
                return false;
            }
        }

        private static bool IsFrozenAppVariable(string name)
        {
            return name.StartsWith("_PYI_", StringComparison.OrdinalIgnoreCase)
                   || name.StartsWith("_MEIPASS", StringComparison.OrdinalIgnoreCase);
        }

        private static string WithoutFolder(string pathVariable, string folder)
        {
            var prefix = folder.TrimEnd(Path.DirectorySeparatorChar) + Path.DirectorySeparatorChar;
            var kept = pathVariable.Split(Path.PathSeparator)
                .Where(entry => !(entry.TrimEnd(Path.DirectorySeparatorChar) + Path.DirectorySeparatorChar)
                    .StartsWith(prefix, StringComparison.OrdinalIgnoreCase));
            return string.Join(Path.PathSeparator.ToString(), kept);
        }
    }
}
