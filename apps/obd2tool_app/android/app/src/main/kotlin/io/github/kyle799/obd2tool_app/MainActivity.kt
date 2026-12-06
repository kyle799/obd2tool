package io.github.kyle799.obd2tool_app

// The phone's Bluetooth Classic (SPP) link to a paired ELM327, for the relay (ADR-0052). Bytes only: the
// tool on the workstation decides what is sent. Channels: "obd2tool/bt" (paired, connect, write,
// disconnect) and "obd2tool/bt/data" (the adapter's bytes, then an end or an error).

import android.Manifest
import android.annotation.SuppressLint
import android.bluetooth.BluetoothManager
import android.bluetooth.BluetoothSocket
import android.content.pm.PackageManager
import android.os.Build
import android.os.Handler
import android.os.Looper
import io.flutter.embedding.android.FlutterActivity
import io.flutter.embedding.engine.FlutterEngine
import io.flutter.plugin.common.EventChannel
import io.flutter.plugin.common.MethodChannel
import java.io.IOException
import java.util.UUID
import java.util.concurrent.Executors

class MainActivity : FlutterActivity() {
    private val spp: UUID = UUID.fromString("00001101-0000-1000-8000-00805F9B34FB")
    private val io = Executors.newSingleThreadExecutor()
    private val main = Handler(Looper.getMainLooper())
    private var socket: BluetoothSocket? = null
    private var sink: EventChannel.EventSink? = null
    private var pendingPermission: MethodChannel.Result? = null

    override fun configureFlutterEngine(engine: FlutterEngine) {
        super.configureFlutterEngine(engine)
        EventChannel(engine.dartExecutor.binaryMessenger, "obd2tool/bt/data").setStreamHandler(
            object : EventChannel.StreamHandler {
                override fun onListen(args: Any?, events: EventChannel.EventSink?) { sink = events }
                override fun onCancel(args: Any?) { sink = null }
            })
        MethodChannel(engine.dartExecutor.binaryMessenger, "obd2tool/bt").setMethodCallHandler { call, result ->
            when (call.method) {
                "permission" -> permission(result)
                "paired" -> paired(result)
                "connect" -> connect(call.argument<String>("address")!!, result)
                "write" -> write(call.argument<ByteArray>("data")!!, result)
                "disconnect" -> { close(); result.success(null) }
                else -> result.notImplemented()
            }
        }
    }

    private fun granted(): Boolean = Build.VERSION.SDK_INT < Build.VERSION_CODES.S ||
        checkSelfPermission(Manifest.permission.BLUETOOTH_CONNECT) == PackageManager.PERMISSION_GRANTED

    private fun permission(result: MethodChannel.Result) {
        if (granted()) { result.success(true); return }
        pendingPermission = result
        requestPermissions(arrayOf(Manifest.permission.BLUETOOTH_CONNECT), 7)
    }

    override fun onRequestPermissionsResult(code: Int, perms: Array<out String>, grants: IntArray) {
        super.onRequestPermissionsResult(code, perms, grants)
        if (code == 7) { pendingPermission?.success(granted()); pendingPermission = null }
    }

    @SuppressLint("MissingPermission")
    private fun paired(result: MethodChannel.Result) {
        if (!granted()) { result.error("permission", "Bluetooth permission not given", null); return }
        val adapter = (getSystemService(BLUETOOTH_SERVICE) as BluetoothManager).adapter
        if (adapter == null || !adapter.isEnabled) { result.error("off", "Bluetooth is off", null); return }
        result.success(adapter.bondedDevices.map { mapOf("name" to (it.name ?: it.address), "address" to it.address) })
    }

    @SuppressLint("MissingPermission")
    private fun connect(address: String, result: MethodChannel.Result) {
        close()
        io.execute {
            try {
                val adapter = (getSystemService(BLUETOOTH_SERVICE) as BluetoothManager).adapter
                // Android 12+ wants BLUETOOTH_SCAN for this; a paired adapter connects without it.
                try { adapter.cancelDiscovery() } catch (_: SecurityException) {}
                val s = adapter.getRemoteDevice(address).createRfcommSocketToServiceRecord(spp)
                s.connect()
                socket = s
                main.post { result.success(null) }
                Thread { read(s) }.start()
            } catch (e: Exception) {
                main.post { result.error("connect", e.message ?: "could not connect", null) }
            }
        }
    }

    private fun read(s: BluetoothSocket) {
        val buf = ByteArray(1024)
        try {
            val input = s.inputStream
            while (true) {
                val n = input.read(buf)
                if (n < 0) break
                val chunk = buf.copyOf(n)
                main.post { sink?.success(chunk) }
            }
            main.post { sink?.endOfStream() }
        } catch (e: IOException) {
            if (socket === s) main.post { sink?.error("read", e.message ?: "adapter link lost", null) }
        }
    }

    private fun write(data: ByteArray, result: MethodChannel.Result) {
        val s = socket ?: run { result.error("closed", "no adapter connected", null); return }
        io.execute {
            try {
                s.outputStream.write(data); s.outputStream.flush()
                main.post { result.success(null) }
            } catch (e: IOException) {
                main.post { result.error("write", e.message ?: "write failed", null) }
            }
        }
    }

    private fun close() {
        val s = socket
        socket = null
        try { s?.close() } catch (_: IOException) {}
    }

    override fun onDestroy() { close(); super.onDestroy() }
}
