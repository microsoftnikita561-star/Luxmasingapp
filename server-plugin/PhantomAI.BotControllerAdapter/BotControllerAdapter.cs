// SPDX-License-Identifier: AGPL-3.0-only
// Exposes XBribo/CS2-Bot-Controller (botcontroller:api) as PhantomAI's input backend.
using BotControllerApi;
using CounterStrikeSharp.API.Core;
using CounterStrikeSharp.API.Core.Capabilities;
using PhantomAI.Contracts;

namespace PhantomAI.BotControllerAdapter;

public sealed class BotControllerBackend : IPhantomInputBackend
{
    private static readonly PluginCapability<IBotControllerApi> Cap = new("botcontroller:api");
    private readonly Dictionary<int, long> _move = new();
    private readonly Dictionary<int, long> _btn = new();

    private static IBotControllerApi? Api()
    {
        try { return Cap.Get(); } catch { return null; }
    }

    public string Name => "CS2-Bot-Controller";
    public bool Available => Api() != null;

    public bool TakeControl(int slot) => Api()?.Lock(slot, LockKind.All) ?? false;
    public bool ReleaseControl(int slot) => Api()?.Unlock(slot, LockKind.All) ?? false;
    public bool LockAim(int slot, bool on) => (on ? Api()?.Lock(slot, LockKind.Aim) : Api()?.Unlock(slot, LockKind.Aim)) ?? false;

    public void SetMovement(int slot, float forwardMove, float leftMove)
    {
        var api = Api();
        if (api == null) return;
        if (_move.TryGetValue(slot, out var id) && api.UpdateUsercmdMovement(slot, id, forwardMove, leftMove)) return;
        _move[slot] = api.StartUsercmdMovement(slot, forwardMove, leftMove);
    }

    public void SetButtons(int slot, ulong buttonMask, int durationMs)
    {
        var api = Api();
        if (api == null) return;
        if (_btn.TryGetValue(slot, out var id)) api.CancelUsercmdInjection(slot, id);
        _btn.Remove(slot);
        if (buttonMask != 0) _btn[slot] = api.InjectUsercmd(slot, buttonMask, durationMs);
    }

    public void Stop(int slot)
    {
        var api = Api();
        if (api == null) return;
        if (_move.Remove(slot, out var m)) api.CancelUsercmdMovement(slot, m);
        if (_btn.Remove(slot, out var b)) api.CancelUsercmdInjection(slot, b);
    }
}

public sealed class AdapterPlugin : BasePlugin
{
    public override string ModuleName => "Phantom AI - Bot-Controller adapter";
    public override string ModuleVersion => "0.1.0";
    private readonly BotControllerBackend _backend = new();

    public override void Load(bool hotReload)
    {
        Capabilities.RegisterPluginCapability(PhantomCapabilities.InputBackend, () => _backend);
    }
}
