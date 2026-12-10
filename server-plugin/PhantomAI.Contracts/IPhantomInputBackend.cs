// SPDX-License-Identifier: MIT
// Shared contract between PhantomAI.Plugin and optional input backends.
// Install the built DLL to addons/counterstrikesharp/shared/PhantomAI.Contracts/.
using CounterStrikeSharp.API.Core.Capabilities;

namespace PhantomAI.Contracts;

/// <summary>A backend that can feed real user-command input to bots.</summary>
public interface IPhantomInputBackend
{
    string Name { get; }
    bool Available { get; }

    /// <summary>Pause the native bot AI for this slot so only our input drives it.</summary>
    bool TakeControl(int slot);
    bool ReleaseControl(int slot);

    /// <summary>Keep the native AI from rewriting view angles.</summary>
    bool LockAim(int slot, bool on);

    /// <summary>Movement in engine units (forward/left move, e.g. +-450 for full key press).</summary>
    void SetMovement(int slot, float forwardMove, float leftMove);

    /// <summary>Hold the given IN_* button mask for durationMs (0 = one command).</summary>
    void SetButtons(int slot, ulong buttonMask, int durationMs);

    void Stop(int slot);
}

public static class PhantomCapabilities
{
    public static readonly PluginCapability<IPhantomInputBackend> InputBackend = new("phantom:input_backend");
}
