param([string]$StateFile)
$ErrorActionPreference = 'Stop'
# ASCII-only PowerShell 5.1 WinForms E2E fixture for Saygo recording and locator tests.
Add-Type -AssemblyName System.Windows.Forms
Add-Type -AssemblyName System.Drawing
Add-Type -ReferencedAssemblies System.Windows.Forms @'
using System;
using System.Runtime.InteropServices;
public class OrderPassiveForm : System.Windows.Forms.Form {
    protected override bool ShowWithoutActivation { get { return true; } }
}
public class OrderFixtureNative {
    [DllImport("user32.dll")] public static extern bool SetProcessDPIAware();
}
'@
[void][OrderFixtureNative]::SetProcessDPIAware()
[Windows.Forms.Application]::SetUnhandledExceptionMode([Windows.Forms.UnhandledExceptionMode]::ThrowException)

function U([int[]]$codes) {
    return (-join ($codes | ForEach-Object { [char]$_ }))
}

$TXT_EMAIL     = U @(0x8D26, 0x53F7)                 # Account
$TXT_PASSWORD  = U @(0x5BC6, 0x7801)                 # Password
$TXT_ORDER_A   = (U @(0x8BA2, 0x5355)) + ' A'        # Order A
$TXT_ORDER_B   = (U @(0x8BA2, 0x5355)) + ' B'        # Order B
$TXT_DETAIL    = U @(0x8BE6, 0x60C5)                 # Detail
$TXT_VIEWING   = U @(0x5F53, 0x524D, 0x67E5, 0x770B, 0xFF1A)

$form = New-Object OrderPassiveForm
$form.Text = 'Saygo Order Manager Demo'
$form.StartPosition = 'Manual'
$form.Location = New-Object Drawing.Point(90, 80)
$form.ClientSize = New-Object Drawing.Size(640, 460)
$form.BackColor = [Drawing.Color]::WhiteSmoke

$lblEmail = New-Object Windows.Forms.Label
$lblEmail.Text = $TXT_EMAIL
$lblEmail.Location = New-Object Drawing.Point(24, 24)
$lblEmail.Size = New-Object Drawing.Size(80, 26)
$form.Controls.Add($lblEmail)

$txtEmail = New-Object Windows.Forms.TextBox
$txtEmail.Name = 'txtEmail'
$txtEmail.AccessibleName = $TXT_EMAIL
$txtEmail.Location = New-Object Drawing.Point(110, 22)
$txtEmail.Size = New-Object Drawing.Size(280, 28)
$form.Controls.Add($txtEmail)

$lblPwd = New-Object Windows.Forms.Label
$lblPwd.Text = $TXT_PASSWORD
$lblPwd.Location = New-Object Drawing.Point(24, 64)
$lblPwd.Size = New-Object Drawing.Size(80, 26)
$form.Controls.Add($lblPwd)

$txtPwd = New-Object Windows.Forms.TextBox
$txtPwd.Name = 'txtPassword'
$txtPwd.AccessibleName = $TXT_PASSWORD
$txtPwd.UseSystemPasswordChar = $true
$txtPwd.Location = New-Object Drawing.Point(110, 62)
$txtPwd.Size = New-Object Drawing.Size(280, 28)
$form.Controls.Add($txtPwd)

$lblDetailHeader = New-Object Windows.Forms.Label
$lblDetailHeader.Name = 'lblDetailHeader'
$lblDetailHeader.Text = 'Ready'
$lblDetailHeader.Location = New-Object Drawing.Point(24, 104)
$lblDetailHeader.Size = New-Object Drawing.Size(560, 28)
$lblDetailHeader.BackColor = [Drawing.Color]::LightYellow
$form.Controls.Add($lblDetailHeader)

$pnlOrders = New-Object Windows.Forms.Panel
$pnlOrders.Location = New-Object Drawing.Point(24, 142)
$pnlOrders.Size = New-Object Drawing.Size(560, 175)
$pnlOrders.BorderStyle = 'FixedSingle'
$form.Controls.Add($pnlOrders)

$stateBag = @{
    openedOrder = ''
    detailClicks = 0
    canvasClicks = 0
    canvasPoint = ''
    swapped = $false
}

function New-OrderRow([string]$orderName, [string]$price, [int]$yPos) {
    $row = New-Object Windows.Forms.Panel
    $row.Location = New-Object Drawing.Point(10, $yPos)
    $row.Size = New-Object Drawing.Size(530, 48)
    $row.BackColor = [Drawing.Color]::White
    $row.BorderStyle = 'FixedSingle'

    $lblName = New-Object Windows.Forms.Label
    $lblName.Text = $orderName
    $lblName.Location = New-Object Drawing.Point(12, 14)
    $lblName.Size = New-Object Drawing.Size(160, 24)
    $row.Controls.Add($lblName)

    $lblPrice = New-Object Windows.Forms.Label
    $lblPrice.Text = $price
    $lblPrice.Location = New-Object Drawing.Point(190, 14)
    $lblPrice.Size = New-Object Drawing.Size(120, 24)
    $row.Controls.Add($lblPrice)

    # Deliberately omit Control.Name so both Detail buttons share identical UIA Name and no static AutomationId.
    $btn = New-Object Windows.Forms.Button
    $btn.Text = $TXT_DETAIL
    $btn.Location = New-Object Drawing.Point(390, 8)
    $btn.Size = New-Object Drawing.Size(110, 32)
    $capturedName = $orderName
    $btn.Add_Click({
        $stateBag.detailClicks = [int]$stateBag.detailClicks + 1
        $stateBag.openedOrder = $capturedName
        $lblDetailHeader.Text = $TXT_VIEWING + $capturedName + ' ' + $TXT_DETAIL
    }.GetNewClosure())
    $row.Controls.Add($btn)

    return @{ Row=$row; Button=$btn }
}

$rowAObj = New-OrderRow $TXT_ORDER_A '$199.00' 10
$rowBObj = New-OrderRow $TXT_ORDER_B '$399.00' 66
$rowDupAObj = New-OrderRow $TXT_ORDER_A '$299.00' 122
$rowDupAObj.Row.Visible = $false

$pnlOrders.Controls.Add($rowAObj.Row)
$pnlOrders.Controls.Add($rowBObj.Row)
$pnlOrders.Controls.Add($rowDupAObj.Row)

# Custom-drawn GDI+ canvas with zero child UIA controls.
$canvas = New-Object Windows.Forms.Panel
$canvas.Location = New-Object Drawing.Point(24, 332)
$canvas.Size = New-Object Drawing.Size(260, 84)
$canvas.BackColor = [Drawing.Color]::LightGreen
$canvas.Add_Paint({
    param($sender, $e)
    $brush = [Drawing.Brushes]::DarkGreen
    $rectBrush = [Drawing.Brushes]::ForestGreen
    $e.Graphics.FillRectangle($rectBrush, 20, 20, 90, 40)
    $e.Graphics.DrawString('Canvas Action', $sender.Font, [Drawing.Brushes]::White, 26, 32)
})
$canvas.Add_MouseDown({
    param($sender, $e)
    $stateBag.canvasClicks = [int]$stateBag.canvasClicks + 1
    $stateBag.canvasPoint = "$($e.X),$($e.Y)"
})
$form.Controls.Add($canvas)

function Rel-Point([Windows.Forms.Control]$ctrl, [int]$dx, [int]$dy) {
    $pt = $ctrl.PointToScreen([Drawing.Point]::new($dx, $dy))
    return @(($pt.X - $form.Left), ($pt.Y - $form.Top))
}

$timer = New-Object Windows.Forms.Timer
$timer.Interval = 100
$timer.Add_Tick({
    if (Test-Path ($StateFile + '.stop')) {
        $timer.Stop()
        $form.Close()
        return
    }
    if (Test-Path ($StateFile + '.swap_and_resize')) {
        Remove-Item -LiteralPath ($StateFile + '.swap_and_resize') -Force -ErrorAction SilentlyContinue
        $form.ClientSize = New-Object Drawing.Size(840, 580)
        $txtEmail.Location = New-Object Drawing.Point(160, 32)
        $txtPwd.Location = New-Object Drawing.Point(160, 76)
        $pnlOrders.Location = New-Object Drawing.Point(80, 180)
        $pnlOrders.Size = New-Object Drawing.Size(680, 210)
        # Swap Order B to top, Order A to bottom, and shift buttons right!
        $rowBObj.Row.Location = New-Object Drawing.Point(12, 10)
        $rowBObj.Row.Size = New-Object Drawing.Size(650, 50)
        $rowBObj.Button.Location = New-Object Drawing.Point(510, 9)
        $rowAObj.Row.Location = New-Object Drawing.Point(12, 74)
        $rowAObj.Row.Size = New-Object Drawing.Size(650, 50)
        $rowAObj.Button.Location = New-Object Drawing.Point(510, 9)
        $rowDupAObj.Row.Location = New-Object Drawing.Point(12, 138)
        $rowDupAObj.Row.Size = New-Object Drawing.Size(650, 50)
        $rowDupAObj.Button.Location = New-Object Drawing.Point(510, 9)
        $canvas.Location = New-Object Drawing.Point(80, 420)
        $txtEmail.Text = ''
        $txtPwd.Text = ''
        $lblDetailHeader.Text = 'Ready'
        $stateBag.openedOrder = ''
        $stateBag.detailClicks = 0
        $stateBag.swapped = $true
    }
    if (Test-Path ($StateFile + '.duplicate_a')) {
        Remove-Item -LiteralPath ($StateFile + '.duplicate_a') -Force -ErrorAction SilentlyContinue
        $rowDupAObj.Row.Visible = $true
    }
    if (Test-Path ($StateFile + '.hide_duplicate_a')) {
        Remove-Item -LiteralPath ($StateFile + '.hide_duplicate_a') -Force -ErrorAction SilentlyContinue
        $rowDupAObj.Row.Visible = $false
    }
    $data = @{
        pid = $PID
        target = $form.Handle.ToInt64()
        window_size = @($form.Width, $form.Height)
        email = $txtEmail.Text
        password_len = $txtPwd.Text.Length
        opened_order = $stateBag.openedOrder
        detail_header = $lblDetailHeader.Text
        detail_clicks = $stateBag.detailClicks
        canvas_clicks = $stateBag.canvasClicks
        canvas_point = $stateBag.canvasPoint
        swapped = $stateBag.swapped
        duplicate_a_visible = $rowDupAObj.Row.Visible
        email_pt = (Rel-Point $txtEmail 40 12)
        password_pt = (Rel-Point $txtPwd 40 12)
        order_a_detail_pt = (Rel-Point $rowAObj.Button 50 15)
        order_b_detail_pt = (Rel-Point $rowBObj.Button 50 15)
        canvas_pt = (Rel-Point $canvas 60 36)
    }
    $json = $data | ConvertTo-Json -Compress
    $tmp = $StateFile + '.tmp'
    [IO.File]::WriteAllText($tmp, $json, [Text.UTF8Encoding]::new($false))
    Move-Item -LiteralPath $tmp -Destination $StateFile -Force
})

$form.Add_Shown({ $timer.Start() })
[Windows.Forms.Application]::Run($form)
