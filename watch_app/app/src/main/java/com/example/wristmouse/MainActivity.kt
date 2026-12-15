package com.example.wristmouse

import android.app.Activity
import android.hardware.Sensor
import android.hardware.SensorEvent
import android.hardware.SensorEventListener
import android.hardware.SensorManager
import android.os.Bundle
import android.view.WindowManager
import android.widget.TextView
import java.net.DatagramPacket
import java.net.DatagramSocket
import java.net.InetAddress
import java.util.concurrent.Executors

class MainActivity : Activity(), SensorEventListener {
    private val MAC_IP = "10.100.102.161"   // ← CHANGE to your Mac's IP
    private val PORT = 5005

    private lateinit var sm: SensorManager
    private val net = Executors.newSingleThreadExecutor()
    private var sock: DatagramSocket? = null
    private var addr: InetAddress? = null
    private val buf = StringBuilder()
    private var n = 0
    private var sent = 0L
    private lateinit var tv: TextView

    override fun onCreate(savedInstanceState: Bundle?) {
        super.onCreate(savedInstanceState)
        tv = TextView(this).apply { text = "starting…"; textSize = 14f; setPadding(40, 80, 40, 40) }
        setContentView(tv)
        window.addFlags(WindowManager.LayoutParams.FLAG_KEEP_SCREEN_ON)
        sm = getSystemService(SENSOR_SERVICE) as SensorManager
        net.execute {
            sock = DatagramSocket()
            addr = InetAddress.getByName(MAC_IP)
        }
    }

    override fun onResume() {
        super.onResume()
        sm.getDefaultSensor(Sensor.TYPE_GYROSCOPE)?.let {
            sm.registerListener(this, it, SensorManager.SENSOR_DELAY_FASTEST)
        }
        sm.getDefaultSensor(Sensor.TYPE_LINEAR_ACCELERATION)?.let {
            sm.registerListener(this, it, SensorManager.SENSOR_DELAY_FASTEST)
        }
    }

    override fun onPause() {
        super.onPause()
        sm.unregisterListener(this)
    }

    override fun onSensorChanged(e: SensorEvent) {
        val tag = if (e.sensor.type == Sensor.TYPE_GYROSCOPE) "g" else "a"
        buf.append(tag).append(',').append(e.timestamp).append(',')
            .append(e.values[0]).append(',').append(e.values[1]).append(',')
            .append(e.values[2]).append('\n')
        if (++n >= 10) {
            val data = buf.toString().toByteArray()
            buf.setLength(0); n = 0
            net.execute {
                val s = sock; val a = addr
                if (s != null && a != null) {
                    try { s.send(DatagramPacket(data, data.size, a, PORT)); sent++ } catch (_: Exception) {}
                }
            }
            if (sent % 20 == 0L) tv.text = "streaming to $MAC_IP\npackets: $sent"
        }
    }

    override fun onAccuracyChanged(s: Sensor?, a: Int) {}
}