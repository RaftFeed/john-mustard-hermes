package meowcaller
import("context";"errors";"testing";"github.com/rs/zerolog")
func TestMediaFailureEndsCall(t *testing.T){
 c:=&Call{};ended:=0;c.OnEnd(func(reason string){if reason!="media-error"{t.Error("unexpected reason")};ended++})
 e:=&engine{c:&Client{log:zerolog.Nop()},calls:map[string]*engineCall{"test":{call:c}}}
 e.reportMediaFailure("test",context.Canceled);if ended!=0{t.Fatal("normal cancellation reported as failure")}
 e.reportMediaFailure("test",errors.New("relay receive failed"));if ended!=1||c.State()!=CallPhaseEnded{t.Fatal("media failure not propagated")}
}
