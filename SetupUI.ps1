<#
.SYNOPSIS
    Modern Nothing-UI Graphical Installer & Uninstaller for Air Mouse.
    Uses native Windows WPF (zero external dependencies, no ugly terminal window).
    Never modifies Windows Wi-Fi, Bluetooth, DNS, proxy, or network settings.
#>
param(
    [ValidateSet("Install", "Uninstall")]
    [string]$Mode = "Install"
)

Add-Type -AssemblyName PresentationFramework
Add-Type -AssemblyName PresentationCore
Add-Type -AssemblyName WindowsBase

$AppDir = Split-Path -Parent $MyInvocation.MyCommand.Path

[xml]$xaml = @"
<Window xmlns="http://schemas.microsoft.com/winfx/2006/xaml/presentation"
        xmlns:x="http://schemas.microsoft.com/winfx/2006/xaml"
        Title="Air Mouse Setup" Width="540" Height="450"
        WindowStartupLocation="CenterScreen"
        WindowStyle="None" AllowsTransparency="True" Background="Transparent"
        ResizeMode="NoResize">
  <Border CornerRadius="22" Background="#0A0A0D" BorderBrush="#262630" BorderThickness="1.2">
    <Border.Effect>
      <DropShadowEffect BlurRadius="28" ShadowDepth="8" Opacity="0.65" Color="#000000"/>
    </Border.Effect>
    <Grid Margin="24,20,24,22">
      <Grid.RowDefinitions>
        <RowDefinition Height="Auto"/>
        <RowDefinition Height="Auto"/>
        <RowDefinition Height="*"/>
        <RowDefinition Height="Auto"/>
        <RowDefinition Height="Auto"/>
      </Grid.RowDefinitions>

      <!-- Draggable Title Bar -->
      <Grid x:Name="DragBar" Grid.Row="0" Background="Transparent" Margin="0,0,0,14">
        <Grid.ColumnDefinitions>
          <ColumnDefinition Width="*"/>
          <ColumnDefinition Width="Auto"/>
        </Grid.ColumnDefinitions>
        <StackPanel Orientation="Vertical">
          <StackPanel Orientation="Horizontal" VerticalAlignment="Center">
            <Ellipse Width="10" Height="10" Fill="#D71921" Margin="0,0,10,0"/>
            <TextBlock x:Name="TitleText" Text="AIR MOUSE · INSTALLER"
                       Foreground="#FFFFFF" FontFamily="Consolas" FontSize="17" FontWeight="Bold"/>
          </StackPanel>
          <TextBlock x:Name="SubText" Text="ISOLATED LOCAL SETUP · NETWORK SETTINGS UNTOUCHED"
                     Foreground="#7E7E8C" FontFamily="Consolas" FontSize="10" Margin="20,4,0,0"/>
        </StackPanel>
        <Button x:Name="CloseBtn" Grid.Column="1" Content="✕" Width="32" Height="32"
                Background="#16161D" Foreground="#A0A0AE" BorderBrush="#282834" BorderThickness="1"
                FontSize="13" FontWeight="Bold" Cursor="Hand">
          <Button.Template>
            <ControlTemplate TargetType="Button">
              <Border Background="{TemplateBinding Background}" BorderBrush="{TemplateBinding BorderBrush}"
                      BorderThickness="{TemplateBinding BorderThickness}" CornerRadius="10">
                <ContentPresenter HorizontalAlignment="Center" VerticalAlignment="Center"/>
              </Border>
            </ControlTemplate>
          </Button.Template>
        </Button>
      </Grid>

      <!-- Info Card -->
      <Border Grid.Row="1" Background="#121217" BorderBrush="#24242E" BorderThickness="1" CornerRadius="14" Padding="14,12" Margin="0,0,0,14">
        <TextBlock x:Name="DescText" TextWrapping="Wrap" Foreground="#C8C8D4" FontFamily="Segoe UI" FontSize="12.5" LineHeight="19"/>
      </Border>

      <!-- Live Step Checklist + Log Card -->
      <Border Grid.Row="2" Background="#111116" BorderBrush="#23232D" BorderThickness="1" CornerRadius="14" Padding="14,12" Margin="0,0,0,14">
        <Grid>
          <Grid.RowDefinitions>
            <RowDefinition Height="Auto"/>
            <RowDefinition Height="Auto"/>
            <RowDefinition Height="Auto"/>
            <RowDefinition Height="Auto"/>
            <RowDefinition Height="*"/>
          </Grid.RowDefinitions>
          <TextBlock x:Name="Step1" Grid.Row="0" Text="○  Stop any active Air Mouse server" Foreground="#7A7A88" FontFamily="Consolas" FontSize="11.5" Margin="0,2"/>
          <TextBlock x:Name="Step2" Grid.Row="1" Text="○  Install isolated Python environment (.venv)" Foreground="#7A7A88" FontFamily="Consolas" FontSize="11.5" Margin="0,2"/>
          <TextBlock x:Name="Step3" Grid.Row="2" Text="○  Prepare local HTTPS Root CA certificate" Foreground="#7A7A88" FontFamily="Consolas" FontSize="11.5" Margin="0,2"/>
          <TextBlock x:Name="Step4" Grid.Row="3" Text="○  Create Desktop &amp; Start Menu shortcuts" Foreground="#7A7A88" FontFamily="Consolas" FontSize="11.5" Margin="0,2"/>
          <TextBox x:Name="LogBox" Grid.Row="4" Margin="0,10,0,0" Background="#0A0A0E" Foreground="#9A9AA8"
                   BorderBrush="#202028" BorderThickness="1" FontFamily="Consolas" FontSize="10.5"
                   IsReadOnly="True" VerticalScrollBarVisibility="Auto" TextWrapping="Wrap" Padding="8,6"/>
        </Grid>
      </Border>

      <!-- Progress Bar -->
      <Border Grid.Row="3" Height="6" CornerRadius="3" Background="#1E1E26" Margin="0,0,0,16" ClipToBounds="True">
        <Border x:Name="ProgressFill" HorizontalAlignment="Left" Width="0" CornerRadius="3" Background="#D71921"/>
      </Border>

      <!-- Action Buttons (Unified Install / Uninstall Manager) -->
      <Grid Grid.Row="4">
        <Grid.ColumnDefinitions>
          <ColumnDefinition Width="*"/>
          <ColumnDefinition Width="Auto"/>
        </Grid.ColumnDefinitions>
        <TextBlock x:Name="FooterStatus" Text="Ready" Foreground="#888896" FontFamily="Consolas" FontSize="11" VerticalAlignment="Center"/>
        <StackPanel Grid.Column="1" Orientation="Horizontal">
          <Button x:Name="ModeSwitchBtn" Content="UNINSTALL" MinWidth="102" Height="38" Margin="0,0,10,0"
                  Background="#1A1A22" Foreground="#FF6B72" BorderBrush="#3B2429" BorderThickness="1"
                  FontFamily="Consolas" FontSize="11" FontWeight="Bold" Cursor="Hand">
            <Button.Template>
              <ControlTemplate TargetType="Button">
                <Border Background="{TemplateBinding Background}" BorderBrush="{TemplateBinding BorderBrush}"
                        BorderThickness="{TemplateBinding BorderThickness}" CornerRadius="12" Padding="14,0">
                  <ContentPresenter HorizontalAlignment="Center" VerticalAlignment="Center"/>
                </Border>
              </ControlTemplate>
            </Button.Template>
          </Button>
          <Button x:Name="PrimaryBtn" Content="INSTALL AIR MOUSE" MinWidth="164" Height="38"
                  Background="#D71921" Foreground="#FFFFFF" BorderBrush="#D71921" BorderThickness="1"
                  FontFamily="Consolas" FontSize="11.5" FontWeight="Bold" Cursor="Hand">
            <Button.Template>
              <ControlTemplate TargetType="Button">
                <Border Background="{TemplateBinding Background}" BorderBrush="{TemplateBinding BorderBrush}"
                        BorderThickness="{TemplateBinding BorderThickness}" CornerRadius="12" Padding="16,0">
                  <ContentPresenter HorizontalAlignment="Center" VerticalAlignment="Center"/>
                </Border>
              </ControlTemplate>
            </Button.Template>
          </Button>
        </StackPanel>
      </Grid>
    </Grid>
  </Border>
</Window>
"@

$reader = New-Object System.Xml.XmlNodeReader $xaml
$window = [Windows.Markup.XamlReader]::Load($reader)

$DragBar      = $window.FindName("DragBar")
$TitleText    = $window.FindName("TitleText")
$SubText      = $window.FindName("SubText")
$DescText     = $window.FindName("DescText")
$CloseBtn     = $window.FindName("CloseBtn")
$Step1        = $window.FindName("Step1")
$Step2        = $window.FindName("Step2")
$Step3        = $window.FindName("Step3")
$Step4        = $window.FindName("Step4")
$LogBox       = $window.FindName("LogBox")
$ProgressFill = $window.FindName("ProgressFill")
$FooterStatus = $window.FindName("FooterStatus")
$PrimaryBtn   = $window.FindName("PrimaryBtn")
$ModeSwitchBtn = $window.FindName("ModeSwitchBtn")

$DragBar.Add_MouseLeftButtonDown({ $window.DragMove() })
$CloseBtn.Add_Click({ $window.Close() })

$stepControls = @($Step1, $Step2, $Step3, $Step4)
$script:ActiveMode = $Mode

function Apply-ModeLabels {
    if ($script:ActiveMode -eq "Install") {
        $TitleText.Text = "AIR MOUSE · SETUP"
        $SubText.Text = "INSTALL / UPDATE IN $AppDir · NETWORK SAFE"
        $DescText.Text = "Installs the isolated Python runtime, PyQt6 multi-display overlay, local HTTPS Root CA certificate, and Start Menu / Desktop shortcuts. Your laptop's Wi-Fi, Bluetooth, and network settings will NOT be modified."
        $PrimaryBtn.Content = if (Test-Path (Join-Path $AppDir ".venv")) { "REPAIR / UPDATE" } else { "INSTALL AIR MOUSE" }
        $PrimaryBtn.Background = New-Object System.Windows.Media.SolidColorBrush ([System.Windows.Media.ColorConverter]::ConvertFromString("#D71921"))
        $PrimaryBtn.Foreground = New-Object System.Windows.Media.SolidColorBrush ([System.Windows.Media.ColorConverter]::ConvertFromString("#FFFFFF"))
        $ModeSwitchBtn.Content = "UNINSTALL"
        $Step1.Text = "○  Stop any running Air Mouse session"
        $Step2.Text = "○  Set up isolated local environment (.venv)"
        $Step3.Text = "○  Generate local HTTPS Root CA & TLS certificate"
        $Step4.Text = "○  Create Desktop & Start Menu shortcuts"
    } else {
        $TitleText.Text = "AIR MOUSE · UNINSTALL"
        $SubText.Text = "CLEAN REMOVAL · NETWORK SETTINGS UNTOUCHED"
        $DescText.Text = "Stops any running Air Mouse server immediately, closes all ports, and removes Desktop & Start Menu shortcuts, local .venv packages, certificates, and caches. Your Wi-Fi, Bluetooth, and network remain untouched."
        $PrimaryBtn.Content = "CONFIRM UNINSTALL"
        $PrimaryBtn.Background = New-Object System.Windows.Media.SolidColorBrush ([System.Windows.Media.ColorConverter]::ConvertFromString("#D71921"))
        $PrimaryBtn.Foreground = New-Object System.Windows.Media.SolidColorBrush ([System.Windows.Media.ColorConverter]::ConvertFromString("#FFFFFF"))
        $ModeSwitchBtn.Content = "← INSTALL"
        $Step1.Text = "○  Stop running Air Mouse server & close ports"
        $Step2.Text = "○  Remove Desktop & Start Menu shortcuts"
        $Step3.Text = "○  Remove local virtual environment (.venv)"
        $Step4.Text = "○  Remove generated certificates & caches"
    }
    if ($script:state) {
        $script:state.finished = $false
        $script:state.success = $false
        $script:state.pct = 0
        $script:state.footer = "Ready"
        $script:state.stepText = @($Step1.Text, $Step2.Text, $Step3.Text, $Step4.Text)
        $script:state.stepStat = @("idle", "idle", "idle", "idle")
    }
}

Apply-ModeLabels

$ModeSwitchBtn.Add_Click({
    if ($script:state.running) { return }
    $script:ActiveMode = if ($script:ActiveMode -eq "Install") { "Uninstall" } else { "Install" }
    Apply-ModeLabels
    Update-UI
})

$script:state = [hashtable]::Synchronized(@{
    running  = $false
    finished = $false
    success  = $false
    pct      = 0
    footer   = "Ready"
    stepText = @($Step1.Text, $Step2.Text, $Step3.Text, $Step4.Text)
    stepStat = @("idle", "idle", "idle", "idle")  # idle | active | done | err
    logs     = New-Object System.Collections.ArrayList
})

function Update-UI {
    $ProgressFill.Width = [Math]::Max(0, [Math]::Min(490, ($script:state.pct / 100.0) * 490))
    $FooterStatus.Text = $script:state.footer
    $brushIdle   = New-Object System.Windows.Media.SolidColorBrush ([System.Windows.Media.ColorConverter]::ConvertFromString("#7A7A88"))
    $brushActive = New-Object System.Windows.Media.SolidColorBrush ([System.Windows.Media.ColorConverter]::ConvertFromString("#FFFFFF"))
    $brushDone   = New-Object System.Windows.Media.SolidColorBrush ([System.Windows.Media.ColorConverter]::ConvertFromString("#30D158"))
    $brushErr    = New-Object System.Windows.Media.SolidColorBrush ([System.Windows.Media.ColorConverter]::ConvertFromString("#FF453A"))

    for ($i = 0; $i -lt 4; $i++) {
        $stepControls[$i].Text = $script:state.stepText[$i]
        switch ($script:state.stepStat[$i]) {
            "active" { $stepControls[$i].Foreground = $brushActive }
            "done"   { $stepControls[$i].Foreground = $brushDone }
            "err"    { $stepControls[$i].Foreground = $brushErr }
            default  { $stepControls[$i].Foreground = $brushIdle }
        }
    }

    $logJoined = ($script:state.logs -join "`r`n")
    if ($LogBox.Text -ne $logJoined) {
        $LogBox.Text = $logJoined
        $LogBox.ScrollToEnd()
    }

    if ($script:state.finished) {
        $script:timer.Stop()
        $PrimaryBtn.IsEnabled = $true
        $ModeSwitchBtn.IsEnabled = $true
        if ($script:state.success) {
            if ($script:ActiveMode -eq "Install") {
                $PrimaryBtn.Content = "LAUNCH AIR MOUSE ▶"
                $PrimaryBtn.Background = New-Object System.Windows.Media.SolidColorBrush ([System.Windows.Media.ColorConverter]::ConvertFromString("#30D158"))
                $PrimaryBtn.Foreground = New-Object System.Windows.Media.SolidColorBrush ([System.Windows.Media.ColorConverter]::ConvertFromString("#08080A"))
            } else {
                $PrimaryBtn.Content = "CLOSE"
                $PrimaryBtn.Background = New-Object System.Windows.Media.SolidColorBrush ([System.Windows.Media.ColorConverter]::ConvertFromString("#F4F4F6"))
                $PrimaryBtn.Foreground = New-Object System.Windows.Media.SolidColorBrush ([System.Windows.Media.ColorConverter]::ConvertFromString("#08080A"))
            }
        } else {
            $PrimaryBtn.Content = "RETRY"
        }
    }
}

$script:timer = New-Object System.Windows.Threading.DispatcherTimer
$script:timer.Interval = [TimeSpan]::FromMilliseconds(120)
$script:timer.Add_Tick({ Update-UI })

$PrimaryBtn.Add_Click({
    if ($script:state.finished -and $script:state.success) {
        if ($script:ActiveMode -eq "Install") {
            $exe = Join-Path $AppDir "Air Mouse.exe"
            if (Test-Path $exe) {
                Start-Process -FilePath $exe -WorkingDirectory $AppDir
            }
        }
        $window.Close()
        return
    }
    if ($script:state.running) { return }

    $script:state.running = $true
    $script:state.finished = $false
    $script:state.success = $false
    $script:state.pct = 5
    $script:state.logs.Clear()
    $PrimaryBtn.IsEnabled = $false
    $ModeSwitchBtn.IsEnabled = $false
    $script:timer.Start()

    $ps = [powershell]::Create()
    $null = $ps.AddScript({
        param($AppDir, $Mode, $st)

        function Log($m) { [void]$st.logs.Add($m) }
        function SetStep($idx, $stat, $label) {
            $prefix = switch ($stat) {
                "active" { "●  " }
                "done"   { "✓  " }
                "err"    { "✕  " }
                default  { "○  " }
            }
            $st.stepStat[$idx] = $stat
            $st.stepText[$idx] = "$prefix$label"
        }

        function Stop-AirMouseProcesses {
            $procs = Get-CimInstance Win32_Process -ErrorAction SilentlyContinue | Where-Object {
                ($_.CommandLine -like "*pc_app.main*" -and $_.CommandLine -like "*Air Mouse*") -or
                ($_.ExecutablePath -like "$AppDir\.venv\*")
            }
            foreach ($p in $procs) {
                try {
                    Stop-Process -Id $p.ProcessId -Force -ErrorAction SilentlyContinue
                    Log "Stopped running Air Mouse process (PID $($p.ProcessId))"
                } catch {}
            }
            Start-Sleep -Milliseconds 700
        }

        try {
            $env:UV_LINK_MODE = "copy"

            if ($Mode -eq "Install") {
                # Step 1: Stop active instance cleanly (prevents os error 5 Access Denied!)
                $st.footer = "Stopping any running Air Mouse..."
                SetStep 0 "active" "Stopping any running Air Mouse session..."
                Stop-AirMouseProcesses
                SetStep 0 "done" "Active Air Mouse sessions stopped"
                $st.pct = 20

                # Step 2: Create / update local .venv
                $st.footer = "Installing isolated Python packages..."
                SetStep 1 "active" "Installing local Python environment (.venv)..."
                $venvDir = Join-Path $AppDir ".venv"
                $venvPy  = Join-Path $venvDir "Scripts\python.exe"
                $reqFile = Join-Path $AppDir "requirements.txt"

                $uvCmd = Get-Command uv -ErrorAction SilentlyContinue
                if (-not $uvCmd) {
                    $localUv = Join-Path $env:USERPROFILE ".local\bin\uv.exe"
                    if (Test-Path $localUv) { $uvCmd = Get-Command $localUv }
                }
                if (-not $uvCmd) {
                    $pyCmd = Get-Command python -ErrorAction SilentlyContinue
                    if (-not $pyCmd) {
                        Log "Installing lightweight uv package manager..."
                        $st.footer = "Installing uv runtime manager..."
                        try {
                            powershell -NoProfile -ExecutionPolicy Bypass -Command "irm https://astral.sh/uv/install.ps1 | iex" 2>&1 | ForEach-Object { Log "$_" }
                            $localUv = Join-Path $env:USERPROFILE ".local\bin\uv.exe"
                            if (Test-Path $localUv) { $uvCmd = Get-Command $localUv }
                            else { $uvCmd = Get-Command uv -ErrorAction SilentlyContinue }
                        } catch {}
                    }
                }
                if ($uvCmd) {
                    if (-not (Test-Path $venvPy)) {
                        Log "Creating Python 3.12 virtual environment via uv..."
                        $o1 = & $uvCmd.Source venv --python 3.12 $venvDir 2>&1
                        $o1 | ForEach-Object { Log "$_" }
                        if ($LASTEXITCODE -ne 0) { throw "Failed to create .venv with uv." }
                    } else {
                        Log "Reusing existing local .venv cleanly..."
                    }
                    Log "Installing/verifying dependencies..."
                    $o2 = & $uvCmd.Source pip install --python $venvDir -r $reqFile 2>&1
                    $o2 | ForEach-Object { Log "$_" }
                    if ($LASTEXITCODE -ne 0) { throw "Package installation failed." }
                } else {
                    $pyCmd = Get-Command python -ErrorAction SilentlyContinue
                    if (-not $pyCmd) { throw "Could not install uv or locate Python. Please check internet connection." }
                    if (-not (Test-Path $venvPy)) {
                        Log "Creating virtual environment via python -m venv..."
                        & $pyCmd.Source -m venv $venvDir 2>&1 | ForEach-Object { Log "$_" }
                        if ($LASTEXITCODE -ne 0) { throw "Failed to create .venv." }
                    }
                    & $venvPy -m pip install -r $reqFile 2>&1 | ForEach-Object { Log "$_" }
                    if ($LASTEXITCODE -ne 0) { throw "pip install failed." }
                }
                SetStep 1 "done" "Local Python environment & packages ready"
                $st.pct = 68

                # Step 3: Local Root CA & Leaf Cert
                $st.footer = "Generating local HTTPS Root CA..."
                SetStep 2 "active" "Generating local HTTPS Root CA & certificate..."
                $certCmd = "import sys; sys.path.insert(0, r'$AppDir'); from pathlib import Path; from pc_app.network_utils import discover_network_interfaces, ensure_self_signed_cert; ifaces = discover_network_interfaces(); ensure_self_signed_cert(Path(r'$AppDir\certs'), [i.ip for i in ifaces]); print('Cert ready for IPs:', [i.ip for i in ifaces])"
                & $venvPy -c $certCmd 2>&1 | ForEach-Object { Log "$_" }
                SetStep 2 "done" "Local HTTPS Root CA & TLS certificate ready"
                $st.pct = 86

                # Step 4: Shortcuts & Windows Start Search Registration
                $st.footer = "Registering Air Mouse.exe in Start Menu & Desktop..."
                SetStep 3 "active" "Creating Start Menu & Desktop app shortcuts..."
                $ws = New-Object -ComObject WScript.Shell
                $desktop = [Environment]::GetFolderPath("Desktop")
                $startMenu = Join-Path $env:APPDATA "Microsoft\Windows\Start Menu\Programs"
                $targetExe = Join-Path $AppDir "Air Mouse.exe"
                $iconPath  = Join-Path $AppDir "assets\AirMouse.ico"
                if (-not (Test-Path $targetExe)) { $targetExe = Join-Path $AppDir "Launch Air Mouse.bat" }
                foreach ($d in @($desktop, $startMenu)) {
                    if ($d -and (Test-Path $d)) {
                        $lnkPath = Join-Path $d "Air Mouse.lnk"
                        $lnk = $ws.CreateShortcut($lnkPath)
                        $lnk.TargetPath = $targetExe
                        $lnk.WorkingDirectory = $AppDir
                        if (Test-Path $iconPath) { $lnk.IconLocation = "$iconPath,0" }
                        $lnk.Description = "Air Mouse - Gyro Remote & Unified Whiteboard"
                        $lnk.Save()
                        Log "App shortcut created: $lnkPath"
                    }
                }
                try {
                    $regPath = "HKCU:\Software\Microsoft\Windows\CurrentVersion\App Paths\Air Mouse.exe"
                    New-Item -Path $regPath -Force | Out-Null
                    Set-ItemProperty -Path $regPath -Name "(Default)" -Value $targetExe
                    Set-ItemProperty -Path $regPath -Name "Path" -Value $AppDir
                    Log "Registered Air Mouse.exe for Windows Search & Run"
                } catch {}
                SetStep 3 "done" "Start Menu & Desktop shortcuts ready (pinnable to Taskbar)"
                $st.pct = 100
                $st.footer = "Install complete! Search 'Air Mouse' in Start or click Launch."
                $st.success = $true
            }
            else {
                # UNINSTALL FLOW
                $st.footer = "Stopping running Air Mouse server..."
                SetStep 0 "active" "Stopping running Air Mouse server & closing ports..."
                Stop-AirMouseProcesses
                SetStep 0 "done" "Air Mouse server stopped & ports closed"
                $st.pct = 25

                $st.footer = "Removing shortcuts..."
                SetStep 1 "active" "Removing Desktop & Start Menu shortcuts..."
                $shortcuts = @(
                    (Join-Path ([Environment]::GetFolderPath("Desktop")) "Air Mouse.lnk"),
                    (Join-Path $env:APPDATA "Microsoft\Windows\Start Menu\Programs\Air Mouse.lnk")
                )
                foreach ($p in $shortcuts) {
                    if (Test-Path $p) {
                        Remove-Item -Force $p -ErrorAction SilentlyContinue
                        Log "Removed shortcut: $p"
                    }
                }
                try {
                    $regPath = "HKCU:\Software\Microsoft\Windows\CurrentVersion\App Paths\Air Mouse.exe"
                    if (Test-Path $regPath) {
                        Remove-Item -Path $regPath -Recurse -Force -ErrorAction SilentlyContinue
                        Log "Removed Windows Search App Paths entry"
                    }
                } catch {}
                SetStep 1 "done" "Shortcuts removed"
                $st.pct = 50

                $st.footer = "Removing local .venv packages..."
                SetStep 2 "active" "Removing local virtual environment (.venv)..."
                $venvDir = Join-Path $AppDir ".venv"
                if (Test-Path $venvDir) {
                    Remove-Item -Recurse -Force $venvDir -ErrorAction Stop
                    Log "Removed $venvDir"
                } else {
                    Log ".venv already removed."
                }
                SetStep 2 "done" "Local virtual environment removed"
                $st.pct = 80

                $st.footer = "Removing certificates & caches..."
                SetStep 3 "active" "Removing generated certificates & caches..."
                foreach ($rel in @("certs", "pc_app\__pycache__", "profiles.json")) {
                    $p = Join-Path $AppDir $rel
                    if (Test-Path $p) {
                        Remove-Item -Recurse -Force $p -ErrorAction SilentlyContinue
                        Log "Removed $p"
                    }
                }
                SetStep 3 "done" "Certificates & caches removed (network untouched)"
                $st.pct = 100
                $st.footer = "Uninstall complete! Your network was not modified."
                $st.success = $true
            }
        } catch {
            Log "ERROR: $($_.Exception.Message)"
            for ($i = 0; $i -lt 4; $i++) {
                if ($st.stepStat[$i] -eq "active") {
                    $st.stepStat[$i] = "err"
                }
            }
            $st.footer = "Error occurred — see log above."
            $st.success = $false
        } finally {
            $st.running = $false
            $st.finished = $true
        }
    }).AddArgument($AppDir).AddArgument($script:ActiveMode).AddArgument($script:state)

    $null = $ps.BeginInvoke()
})

$null = $window.ShowDialog()
