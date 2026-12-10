// SPDX-License-Identifier: MIT
using System.Text.Json;
using Microsoft.Extensions.Logging;
using System.Text.Json.Nodes;
using System.Text.Json.Serialization;
using CounterStrikeSharp.API;
using CounterStrikeSharp.API.Core;
using CounterStrikeSharp.API.Core.Attributes.Registration;
using CounterStrikeSharp.API.Modules.Commands;
using PhantomAI.Bridge;
using PhantomAI.Contracts;
using PhantomAI.Control;
using PhantomAI.Scenario;
using PhantomAI.State;

namespace PhantomAI;

public sealed class PluginConfig : BasePluginConfig
{
    [JsonPropertyName("BrainHost")] public string BrainHost { get; set; } = "127.0.0.1";
    [JsonPropertyName("BrainPort")] public int BrainPort { get; set; } = 27555;
    /// <summary>Send a snapshot every N ticks (2 = 32 Hz at 64 tick).</summary>
    [JsonPropertyName("SnapshotEveryTicks")] public int SnapshotEveryTicks { get; set; } = 2;
    /// <summary>Recompute visibility traces every N snapshots.</summary>
    [JsonPropertyName("VisEveryNSnapshots")] public int VisEveryNSnapshots { get; set; } = 1;
    [JsonPropertyName("MaxVisDistance")] public float MaxVisDistance { get; set; } = 4500f;
    /// <summary>auto|backend|fields|kinematic|native_only</summary>
    [JsonPropertyName("Driver")] public string Driver { get; set; } = "auto";
    [JsonPropertyName("ChatPrefix")] public string ChatPrefix { get; set; } = "!ph";
}

public sealed class PhantomPlugin : BasePlugin, IPluginConfig<PluginConfig>
{
    public override string ModuleName => "Phantom AI";
    public override string ModuleVersion => "0.1.0";
    public override string ModuleAuthor => "Project Phantom AI";
    public override string ModuleDescription => "Bridge between CS2 and the Phantom AI brain (training bots).";

    public PluginConfig Config { get; set; } = new();
    private BridgeClient? _bridge;
    private readonly EventCollector _events = new();
    private readonly GameState _game = new();
    private SnapshotBuilder? _snap;
    private BotExecutor? _exec;
    private ScenarioRunner? _scenario;
    private Probe? _probe;
    private IPhantomInputBackend? _backend;
    private JsonObject? _lastProbe;
    private int _tickCounter;
    private float _nextBeep;

    public void OnConfigParsed(PluginConfig config) => Config = config;

    public override void Load(bool hotReload)
    {
        _snap = new SnapshotBuilder(_events, Config);
        _exec = new BotExecutor(new KinematicDriver());
        _scenario = new ScenarioRunner(Log);
        _probe = new Probe(() => _backend, Log) { OnDone = OnProbeDone };
        _bridge = new BridgeClient(Config.BrainHost, Config.BrainPort);
        _bridge.Start();
        LoadProbe();

        RegisterListener<Listeners.OnTick>(OnTick);
        RegisterListener<Listeners.OnMapStart>(_ => Server.NextFrame(() => SendHello()));

        RegisterEventHandler<EventRoundStart>((e, i) => { _game.OnRoundStart(); _events.Simple("round_start"); return HookResult.Continue; });
        RegisterEventHandler<EventRoundFreezeEnd>((e, i) => { _game.OnFreezeEnd(); _events.Simple("round_freeze_end"); return HookResult.Continue; });
        RegisterEventHandler<EventRoundEnd>((e, i) =>
        {
            _game.OnRoundEnd(e.Winner);
            _bridge?.Send(JsonSerializer.Serialize(new { type = "round_end", winner = e.Winner, reason = e.Reason, tick = Server.TickCount }));
            return HookResult.Continue;
        });
        RegisterEventHandler<EventPlayerDeath>((e, i) => { _events.PlayerDeath(e); return HookResult.Continue; });
        RegisterEventHandler<EventPlayerHurt>((e, i) => { _events.PlayerHurt(e); return HookResult.Continue; });
        RegisterEventHandler<EventWeaponFire>((e, i) =>
        {
            _events.WeaponFire(e);
            if (e.Userid != null) _probe?.CountFire(e.Userid.Slot);
            return HookResult.Continue;
        });
        RegisterEventHandler<EventPlayerSound>((e, i) => { _events.PlayerSound(e); return HookResult.Continue; });
        RegisterEventHandler<EventPlayerJump>((e, i) => { _events.Jump(e); return HookResult.Continue; });
        RegisterEventHandler<EventWeaponReload>((e, i) => { _events.Reload(e); return HookResult.Continue; });
        RegisterEventHandler<EventBombPlanted>((e, i) =>
        {
            _game.OnBombPlanted();
            _events.BombPlanted(e, _game.BombSite);
            _nextBeep = Server.CurrentTime + 1f;
            return HookResult.Continue;
        });
        RegisterEventHandler<EventBombDefused>((e, i) => { _game.BombDefused = true; _events.Simple("bomb_defused", e.Userid); return HookResult.Continue; });
        RegisterEventHandler<EventBombExploded>((e, i) => { _game.BombExploded = true; _events.Simple("bomb_exploded"); return HookResult.Continue; });
        AddCommandListener("say", OnSay);
        AddCommandListener("say_team", OnSay);
        Log($"loaded; brain at {Config.BrainHost}:{Config.BrainPort}");
    }

    public override void OnAllPluginsLoaded(bool hotReload)
    {
        try
        {
            _backend = PhantomCapabilities.InputBackend.Get();
        }
        catch (Exception e)
        {
            _backend = null;
            Log("no input backend: " + e.Message);
        }
        Log("input backend: " + (_backend?.Name ?? "none"));
        SelectDriver();
    }

    public override void Unload(bool hotReload)
    {
        _bridge?.Dispose();
    }

    private void Log(string s)
    {
        Logger.LogInformation("[Phantom] {Msg}", s);
        Console.WriteLine("[Phantom] " + s);
    }

    // ------------------------------------------------------------- driver
    private void LoadProbe()
    {
        try
        {
            var f = Path.Combine(ModuleDirectory, "probe.json");
            if (File.Exists(f)) _lastProbe = JsonNode.Parse(File.ReadAllText(f)) as JsonObject;
        }
        catch { _lastProbe = null; }
    }

    private void SelectDriver()
    {
        string want = Config.Driver;
        if (want == "auto") want = _lastProbe?["recommended_driver"]?.GetValue<string>() ?? (_backend is { Available: true } ? "backend" : "kinematic");
        IBotDriver d = want switch
        {
            "backend" when _backend is { Available: true } => new BackendDriver(_backend),
            "fields" => new FieldDriver { CanFire = _lastProbe?["fields_drive_fire"]?.GetValue<bool>() == true },
            _ => new KinematicDriver(),
        };
        _exec!.SetDriver(d);
        _exec.Enabled = want != "native_only";
        Log($"driver: {d.Name} (requested {Config.Driver}, enabled={_exec.Enabled})");
    }

    private void OnProbeDone(JsonObject r)
    {
        _lastProbe = r;
        try { File.WriteAllText(Path.Combine(ModuleDirectory, "probe.json"), r.ToJsonString(new JsonSerializerOptions { WriteIndented = true })); }
        catch (Exception e) { Log("cannot save probe.json: " + e.Message); }
        r["type"] = "probe_result";
        _bridge?.Send(r.ToJsonString());
        SelectDriver();
    }

    // --------------------------------------------------------------- tick
    private void OnTick()
    {
        _probe?.Tick();
        if (_bridge == null || _snap == null || _exec == null) return;
        while (_bridge.TryReceive(out var msg))
            if (msg != null) Handle(msg);
        if (_probe is not { Running: true }) _exec.Tick();
        if (_game.PlantedBomb is { IsValid: true } c4 && !_game.BombDefused && Server.CurrentTime >= _nextBeep)
        {
            _nextBeep = Server.CurrentTime + 1f;
            var o = c4.AbsOrigin!;
            _events.BombBeep(o.X, o.Y, o.Z);
        }
        if (++_tickCounter % Math.Max(1, Config.SnapshotEveryTicks) != 0 || !_bridge.Connected) return;
        try
        {
            _bridge.Send(_snap.Build(_game));
        }
        catch (Exception e)
        {
            Log("snapshot failed: " + e.Message);
        }
    }

    private void Handle(JsonObject m)
    {
        switch (m["type"]?.GetValue<string>())
        {
            case "commands":
                if (m["bots"] is JsonArray bots) _exec!.OnCommands(bots);
                break;
            case "release":
                if (m["slots"] is JsonArray rs) foreach (var s in rs) _exec!.Release(s!.GetValue<int>());
                break;
            case "scenario":
                if (m["actions"] is JsonArray acts)
                {
                    var res = _scenario!.Run(acts);
                    _bridge!.Send(JsonSerializer.Serialize(new
                    {
                        type = "scenario_result", id = m["id"]?.GetValue<string>() ?? "",
                        results = res.Select(r => new { op = r.op, ok = r.ok, info = r.info }),
                    }));
                }
                break;
            case "probe":
                _probe!.Start();
                break;
            case "export_map":
                _bridge!.Send(MapExporter.Export());
                break;
            case "set_driver":
                Config.Driver = m["driver"]?.GetValue<string>() ?? "auto";
                SelectDriver();
                break;
            case "ping":
                _bridge!.Send(JsonSerializer.Serialize(new { type = "pong", tick = Server.TickCount, t = m["t"]?.GetValue<double>() ?? 0 }));
                break;
        }
    }

    private void SendHello()
    {
        _bridge?.Send(JsonSerializer.Serialize(new
        {
            type = "hello", plugin = ModuleVersion, map = Server.MapName, tickrate = (int)Math.Round(1.0 / Server.TickInterval),
            driver = _exec?.Driver.Name, backend = _backend?.Name ?? "none",
            probe = _lastProbe?.ToJsonString(),
        }));
    }

    // ------------------------------------------------------------- commands
    [ConsoleCommand("phantom_status", "Phantom AI status")]
    public void CmdStatus(CCSPlayerController? caller, CommandInfo info)
    {
        info.ReplyToCommand($"[Phantom] brain connected={_bridge?.Connected} sent={_bridge?.Sent} recv={_bridge?.Received} " +
                            $"dropped={_bridge?.Dropped} err='{_bridge?.LastError}' driver={_exec?.Driver.Name} " +
                            $"snapshot_ms={_snap?.LastBuildMs:F3} traces={_snap?.LastTraces} phase={_game.Phase}");
    }

    [ConsoleCommand("phantom_probe", "Measure which bot control mechanisms work on this build")]
    public void CmdProbe(CCSPlayerController? caller, CommandInfo info)
    {
        _probe!.Start();
        info.ReplyToCommand("[Phantom] probe started (~3 s); results in console and probe.json");
    }

    [ConsoleCommand("phantom_export_map", "Export nav areas, spawns and bomb sites to the brain")]
    public void CmdExport(CCSPlayerController? caller, CommandInfo info)
    {
        var json = MapExporter.Export();
        _bridge?.Send(json);
        try { File.WriteAllText(Path.Combine(ModuleDirectory, $"nav_{Server.MapName}.json"), json); } catch { }
        info.ReplyToCommand($"[Phantom] exported {Server.MapName} ({json.Length} bytes)");
    }

    [ConsoleCommand("phantom_driver", "phantom_driver <auto|backend|fields|kinematic|native_only>")]
    [CommandHelper(minArgs: 1, usage: "<driver>")]
    public void CmdDriver(CCSPlayerController? caller, CommandInfo info)
    {
        Config.Driver = info.GetArg(1);
        SelectDriver();
        info.ReplyToCommand($"[Phantom] driver -> {_exec!.Driver.Name}");
    }

    private HookResult OnSay(CCSPlayerController? c, CommandInfo info)
    {
        var text = info.ArgCount > 1 ? info.GetArg(1) : "";
        if (c == null || c.IsBot || !text.StartsWith(Config.ChatPrefix, StringComparison.OrdinalIgnoreCase)) return HookResult.Continue;
        _bridge?.Send(JsonSerializer.Serialize(new { type = "chat_command", slot = c.Slot, text = text[Config.ChatPrefix.Length..].Trim() }));
        return HookResult.Continue;
    }
}
