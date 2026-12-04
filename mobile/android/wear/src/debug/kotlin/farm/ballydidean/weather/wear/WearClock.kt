package farm.ballydidean.weather.wear

import android.content.Context
import java.time.Instant

object WearClock {
    // keep clock injection confined to debug instrumentation
    fun now(context: Context): Instant {
        val fixed = context.getSharedPreferences("weather-wear-debug", Context.MODE_PRIVATE).getString("now", null)
        return fixed?.let(Instant::parse) ?: Instant.now()
    }
}
