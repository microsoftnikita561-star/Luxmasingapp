// SPDX-License-Identifier: MIT
using System.Text.Json;
using System.Text.Json.Nodes;
using CounterStrikeSharp.API;
using CounterStrikeSharp.API.Core;
using CounterStrikeSharp.API.Modules.Utils;
using PhantomAI.Contracts;
using PhantomAI.State;
using Vector = CounterStrikeSharp.API.Modules.Utils.Vector;

namespace PhantomAI.Control;

/// <summary>
/// `phantom_probe`: measures, on the running server, which bot-control
/// mechanisms actually work in the current CS2 build.  Nothing is assumed:
/// every check moves/aims/fires a real bot and reads the result back.
/// </summary>
public sealed class Probe
{
    private readonly Func<IPhantomInputBackend?> _backend;
    private readonly Action<string> _log;
    private readonly List<(int tick, Action act)> _steps = new();
    private int _start;
    public bool Running { get; private set; }
    public JsonObject Result = new();
    public Action<JsonObject>? OnDone;
    private CCSPlayerController? _bot;
    private readonly Dictionary<int, int> _fires = new();
    private Action? _perTick;

    public Probe(Func<IPhantomInputBackend?> backend, Action<string> log)
    {
        _backend = backend;
        _log = log;
    }

    public void CountFire(int slot) => _fires[slot] = _fires.GetValueOrDefault(slot) + 1;

    private static float Dist(Vector a, Vector b) => MathF.Sqrt((a.X - b.X) * (a.X - b.X) + (a.Y - b.Y) * (a.Y - b.Y));

    public void Start()
    {
        if (Running) return;
        _bot = Utilities.GetPlayers().FirstOrDefault(p => p is { IsValid: true, IsBot: true, PawnIsAlive: true });
        Result = new JsonObject { ["started_tick"] = Server.TickCount, ["map"] = Server.MapName };
        if (_bot == null)
        {
            Result["error"] = "no alive bot: add one (bot_add) and run phantom_probe again";
            Finish();
            return;
        }
        Running = true;
        _start = Server.TickCount;
        _steps.Clear();
        var c = _bot;
        var pawn = SnapshotBuilder.Pawn(c)!;
        Result["bot_slot"] = c.Slot;

        // 0) LOS trace sanity: down must hit the floor, a short ray upward must not.
        var eye = SnapshotBuilder.Eye(pawn);
        var opt = new TraceOptions { InteractsWith = Contents.Solid | Contents.WorldGeometry };
        var down = Trace.TraceEndShape(eye, new Vector(eye.X, eye.Y, eye.Z - 400), pawn, opt);
        var up = Trace.TraceEndShape(eye, new Vector(eye.X, eye.Y, eye.Z + 4), pawn, opt);
        Result["trace_down_hits"] = down.DidHit();
        Result["trace_up4_clear"] = !up.DidHit();
        Result["trace_works"] = down.DidHit() && !up.DidHit();

        // 1) Teleport + angle persistence with native AI running
        Vector p0 = new(0, 0, 0);
        At(2, () =>
        {
            var pw = SnapshotBuilder.Pawn(c)!;
            p0 = new Vector(pw.AbsOrigin!.X, pw.AbsOrigin.Y, pw.AbsOrigin.Z);
            pw.Teleport(null, new QAngle(10f, pw.EyeAngles.Y + 90f, 0), null);
            Result["angle_target_yaw"] = pw.EyeAngles.Y;
        });
        At(18, () =>
        {
            var pw = SnapshotBuilder.Pawn(c)!;
            float target = Result["angle_target_yaw"]!.GetValue<float>();
            float diff = MathF.Abs(((pw.EyeAngles.Y - target + 540f) % 360f) - 180f);
            Result["angles_persist_16_ticks_deg_error"] = diff;
            Result["angles_persist_with_native_ai"] = diff < 5f;
        });

        // 2) CBot field injection: forward speed + attack button for 64 ticks
        Vector pf = new(0, 0, 0);
        At(20, () =>
        {
            var pw = SnapshotBuilder.Pawn(c)!;
            pf = new Vector(pw.AbsOrigin!.X, pw.AbsOrigin.Y, pw.AbsOrigin.Z);
            _fires[c.Slot] = 0;
            _perTick = () =>
            {
                var b = SnapshotBuilder.Pawn(c)?.Bot;
                if (b == null) return;
                b.ForwardSpeed = 250f;
                b.ButtonFlags = (ulong)PlayerButtons.Attack;
            };
        });
        At(84, () =>
        {
            _perTick = null;
            var pw = SnapshotBuilder.Pawn(c)!;
            float moved = Dist(pw.AbsOrigin!, pf);
            Result["fields_moved_units"] = moved;
            Result["fields_fire_events"] = _fires.GetValueOrDefault(c.Slot);
            Result["fields_drive_movement"] = moved > 100f;
            Result["fields_drive_fire"] = _fires.GetValueOrDefault(c.Slot) > 0;
        });

        // 3) Kinematic teleport movement (the robust fallback)
        At(90, () =>
        {
            var pw = SnapshotBuilder.Pawn(c)!;
            pf = new Vector(pw.AbsOrigin!.X, pw.AbsOrigin.Y, pw.AbsOrigin.Z);
            var dst = new Vector(pf.X + 48f, pf.Y, pf.Z);
            pw.Teleport(dst, null, new Vector(0, 0, 0));
        });
        At(92, () =>
        {
            var pw = SnapshotBuilder.Pawn(c)!;
            float moved = Dist(pw.AbsOrigin!, pf);
            Result["teleport_moved_units"] = moved;
            Result["teleport_works"] = moved > 40f;
        });

        // 4) Input backend (Bot-Controller adapter), if installed
        var be = _backend();
        Result["backend"] = be?.Name ?? "none";
        Result["backend_available"] = be?.Available ?? false;
        if (be is { Available: true })
        {
            At(100, () =>
            {
                be.TakeControl(c.Slot);
                be.LockAim(c.Slot, true);
                var pw = SnapshotBuilder.Pawn(c)!;
                pf = new Vector(pw.AbsOrigin!.X, pw.AbsOrigin.Y, pw.AbsOrigin.Z);
                _fires[c.Slot] = 0;
                _perTick = () => { be.SetMovement(c.Slot, 450f, 0f); be.SetButtons(c.Slot, (ulong)PlayerButtons.Attack, 0); };
            });
            At(164, () =>
            {
                _perTick = null;
                be.Stop(c.Slot);
                var pw = SnapshotBuilder.Pawn(c)!;
                float moved = Dist(pw.AbsOrigin!, pf);
                Result["backend_moved_units"] = moved;
                Result["backend_fire_events"] = _fires.GetValueOrDefault(c.Slot);
                Result["backend_drive_movement"] = moved > 100f;
                Result["backend_drive_fire"] = _fires.GetValueOrDefault(c.Slot) > 0;
                be.LockAim(c.Slot, false);
                be.ReleaseControl(c.Slot);
            });
        }
        At(170, Finish);
    }

    private void At(int dt, Action a) => _steps.Add((dt, a));

    public void Tick()
    {
        if (!Running) return;
        int el = Server.TickCount - _start;
        try
        {
            _perTick?.Invoke();
            foreach (var s in _steps.Where(s => s.tick == el).ToList()) s.act();
        }
        catch (Exception e)
        {
            Result["error"] = e.Message;
            Finish();
        }
    }

    private void Finish()
    {
        Running = false;
        _perTick = null;
        Result["recommended_driver"] =
            Result["backend_drive_movement"]?.GetValue<bool>() == true && Result["backend_drive_fire"]?.GetValue<bool>() == true ? "backend"
            : Result["fields_drive_movement"]?.GetValue<bool>() == true && Result["fields_drive_fire"]?.GetValue<bool>() == true ? "fields"
            : Result["teleport_works"]?.GetValue<bool>() == true ? "kinematic"
            : "native_only";
        _log("probe: " + Result.ToJsonString(new JsonSerializerOptions { WriteIndented = false }));
        OnDone?.Invoke(Result);
    }
}
