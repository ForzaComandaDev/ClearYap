using System;
using System.Diagnostics;
using System.IO;
using System.Windows.Forms;

namespace ClearYapLauncher
{
    internal static class Program
    {
        [STAThread]
        private static int Main(string[] args)
        {
            string baseDir = AppDomain.CurrentDomain.BaseDirectory;
            string pythonw = Path.Combine(baseDir, "venv", "Scripts", "pythonw.exe");
            string pythonFallback = Path.Combine(baseDir, "venv", "Scripts", "python.exe");
            string appScript = Path.Combine(baseDir, "app.py");

            string exeToRun = File.Exists(pythonw) ? pythonw : pythonFallback;

            if (!File.Exists(exeToRun) || !File.Exists(appScript))
            {
                MessageBox.Show(
                    "ClearYap environment is not installed or incomplete.\n\n" +
                    "Please re-run ClearYap-Setup-v1.0.1.exe to repair the installation.",
                    "ClearYap v1.0.1",
                    MessageBoxButtons.OK,
                    MessageBoxIcon.Error
                );
                return 1;
            }

            string extraArgs = args.Length > 0 ? " " + string.Join(" ", args) : string.Empty;

            var psi = new ProcessStartInfo
            {
                FileName = exeToRun,
                Arguments = "\"" + appScript + "\"" + extraArgs,
                WorkingDirectory = baseDir,
                UseShellExecute = false,
                CreateNoWindow = true
            };

            try
            {
                using (Process proc = Process.Start(psi))
                {
                    if (proc != null)
                    {
                        try
                        {
                            proc.PriorityClass = ProcessPriorityClass.BelowNormal;
                        }
                        catch
                        {
                            // Ignore if OS restricts priority adjustment
                        }
                    }
                }
                return 0;
            }
            catch (Exception ex)
            {
                MessageBox.Show(
                    "Failed to launch ClearYap:\n" + ex.Message,
                    "ClearYap v1.0.1",
                    MessageBoxButtons.OK,
                    MessageBoxIcon.Error
                );
                return 1;
            }
        }
    }
}
