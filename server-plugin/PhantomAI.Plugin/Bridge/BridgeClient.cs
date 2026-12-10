// SPDX-License-Identifier: MIT
using System.Collections.Concurrent;
using System.Net.Sockets;
using System.Text;
using System.Text.Json.Nodes;

namespace PhantomAI.Bridge;

/// <summary>
/// Newline-delimited JSON over TCP to the Python brain (127.0.0.1:27555 by default).
/// All socket I/O happens on a background thread; the game thread only enqueues
/// outgoing lines and drains incoming messages (never blocks a tick).
/// </summary>
public sealed class BridgeClient : IDisposable
{
    private readonly string _host;
    private readonly int _port;
    private readonly ConcurrentQueue<string> _out = new();
    private readonly ConcurrentQueue<JsonObject> _in = new();
    private readonly CancellationTokenSource _cts = new();
    private Thread? _thread;
    private volatile bool _connected;
    public bool Connected => _connected;
    public long Sent;
    public long Received;
    public long Dropped;
    public string LastError = "";

    public BridgeClient(string host, int port)
    {
        _host = host;
        _port = port;
    }

    public void Start()
    {
        _thread = new Thread(Loop) { IsBackground = true, Name = "PhantomBridge" };
        _thread.Start();
    }

    public void Send(string line)
    {
        // keep the queue bounded: drop oldest snapshots if the brain is slow
        while (_out.Count > 64 && _out.TryDequeue(out _)) Interlocked.Increment(ref Dropped);
        _out.Enqueue(line);
    }

    public bool TryReceive(out JsonObject? msg) => _in.TryDequeue(out msg);

    private void Loop()
    {
        var token = _cts.Token;
        while (!token.IsCancellationRequested)
        {
            try
            {
                using var client = new TcpClient();
                client.NoDelay = true;
                var connect = client.ConnectAsync(_host, _port);
                if (!connect.Wait(2000, token)) throw new TimeoutException("connect timeout");
                using var stream = client.GetStream();
                _connected = true;
                LastError = "";
                var reader = new StreamReader(stream, Encoding.UTF8);
                var readTask = reader.ReadLineAsync(token).AsTask();
                while (!token.IsCancellationRequested && client.Connected)
                {
                    while (_out.TryDequeue(out var line))
                    {
                        var bytes = Encoding.UTF8.GetBytes(line + "\n");
                        stream.Write(bytes, 0, bytes.Length);
                        Interlocked.Increment(ref Sent);
                    }
                    if (readTask.Wait(2, token))
                    {
                        var l = readTask.Result;
                        if (l == null) break; // closed
                        if (l.Length > 0)
                        {
                            try
                            {
                                if (JsonNode.Parse(l) is JsonObject o) { _in.Enqueue(o); Interlocked.Increment(ref Received); }
                            }
                            catch (Exception e) { LastError = "bad json: " + e.Message; }
                        }
                        readTask = reader.ReadLineAsync(token).AsTask();
                    }
                }
            }
            catch (OperationCanceledException) { break; }
            catch (Exception e) { LastError = e.GetType().Name + ": " + e.Message; }
            _connected = false;
            try { Task.Delay(1000, token).Wait(token); } catch { break; }
        }
    }

    public void Dispose()
    {
        _cts.Cancel();
        _thread?.Join(500);
    }
}
