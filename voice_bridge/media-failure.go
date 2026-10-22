package meowcaller
import("context";"errors")
// Surface relay/decoder failures through the call lifecycle instead of waiting in silence.
func(e *engine)reportMediaFailure(id string,err error){if err!=nil&&!errors.Is(err,context.Canceled){e.onTerminate(id,"media-error")}}
