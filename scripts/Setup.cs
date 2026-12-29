using System;
using System.Diagnostics;
using System.IO;
using System.Windows.Forms;

internal static class Setup {
    [STAThread]
    private static int Main(string[] args) {
        string root = AppDomain.CurrentDomain.BaseDirectory;
        try {
            var app = new ProcessStartInfo(Path.Combine(root, @"python\pythonw.exe"), "-I -B -X utf8 installer.py");
            app.UseShellExecute = false;
            app.WorkingDirectory = root;
            app.CreateNoWindow = true;
            if (!File.Exists(Path.Combine(root, "installer.py"))) throw new FileNotFoundException();
            if (args.Length == 1 && args[0] == "--self-test") {
                app.Arguments += " --self-test";
                using (Process child = Process.Start(app)) {
                    child.WaitForExit();
                    return child.ExitCode;
                }
            }
            Process.Start(app);
            return 0;
        } catch {
            MessageBox.Show("Распакуйте весь ZIP и запустите Setup.exe из папки onlinePBX.",
                            "onlinePBX", MessageBoxButtons.OK, MessageBoxIcon.Error);
            return 1;
        }
    }
}
