@echo off
rem Builds CFA-Launcher.exe with the C# compiler that ships with Windows.
cd /d "%~dp0"
"%WINDIR%\Microsoft.NET\Framework\v4.0.30319\csc.exe" /nologo /target:winexe /platform:x86 /optimize+ /warnaserror+ /out:CFA-Launcher.exe /r:System.Windows.Forms.dll /r:System.Drawing.dll Launcher.cs
