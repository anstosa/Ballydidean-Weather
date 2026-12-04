package farm.ballydidean.weather.wear

import android.content.Context
import java.time.Instant

object WearClock {
    // use the real device clock in production
    fun now(context: Context): Instant = Instant.now()
}
