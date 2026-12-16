using System;
using System.Diagnostics;
using System.IO;
using System.Reflection;
using System.Windows.Forms;

[assembly: AssemblyTitle("Damai Helper")]
[assembly: AssemblyVersion("1.2.3.0")]
[assembly: AssemblyFileVersion("1.2.3.0")]
internal static class Portable {
    [STAThread]
    static int Main(string[] args) {
        string root = AppDomain.CurrentDomain.BaseDirectory;
        try {
            string python = Path.Combine(root, @"runtime\python\python.exe");
            string launcher = Path.Combine(root, "portable_launcher.py");
            if (!File.Exists(python) || !File.Exists(launcher))
                throw new FileNotFoundException("请先完整解压，再从 DamaiHelper 文件夹启动程序。");
            string mode = args.Length == 0 ? "--start" : args[0];
            if (mode != "--start" && mode != "--stop" && mode != "--check")
                throw new ArgumentException("支持的选项为 --start、--check 和 --stop。");
            var info = new ProcessStartInfo(python, "-E -s -B -X utf8 \"" + launcher + "\" " + mode) {
                WorkingDirectory = root, UseShellExecute = false, CreateNoWindow = true
            };
            using (var process = Process.Start(info)) {
                process.WaitForExit();
                if (process.ExitCode != 0)
                    throw new Exception("运行失败。请运行环境检查.cmd 并查看 logs 文件夹。");
            }
            return 0;
        } catch (Exception e) {
            if (Environment.GetEnvironmentVariable("DAMAI_NO_BROWSER") == null)
                MessageBox.Show(e.Message, "Damai Helper", MessageBoxButtons.OK, MessageBoxIcon.Error);
            return 1;
        }
    }
}
