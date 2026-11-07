/*
 * KylinKeystore OHOS ArkTS GUI sample.
 *
 * Five operations (Set / Get / Delete / Exists / Backend) plus the in-app
 * self-test (E2E-23). The screen never renders a secret value — only its entry
 * name, whether it exists, and its length; `Secret.toString()` is masked by the
 * wrapper itself.
 */
import { KylinKeystore, Secret } from '@kylinlab/kylinkeystore';
import { runSelfTest } from '../common/SelfTest';

@Entry
@Component
struct Index {
  @State name: string = 'sample-ohos-arkts/entry';
  @State value: string = '';
  @State status: string = 'OHOS Asset Store — checking backend…';
  @State output: string = '';

  aboutToAppear(): void {
    try {
      this.status = `backend: ${KylinKeystore.backendName()}`;
    } catch (failure) {
      this.status = `keystore unavailable: ${(failure as Error).message}`;
    }
  }

  private report(line: string): void {
    this.output = line;
  }

  @Builder
  actionButton(label: string, action: () => void) {
    Button(label)
      .fontSize(13)
      .onClick(() => {
        try {
          action();
        } catch (failure) {
          this.report(`error: ${(failure as Error).message}`);
        }
      })
  }

  build() {
    Column({ space: 14 }) {
      Text('KylinKeystore · OHOS ArkTS sample')
        .fontSize(20)
        .fontWeight(FontWeight.Bold)
      Text(this.status)
        .fontSize(13)
        .fontColor('#555555')
      TextInput({ text: this.name, placeholder: 'entry name' })
        .onChange((next: string) => {
          this.name = next;
        })
      TextInput({ text: this.value, placeholder: 'value (sent to the keystore, never displayed)' })
        .type(InputType.Password)
        .onChange((next: string) => {
          this.value = next;
        })
      Flex({ wrap: FlexWrap.Wrap, justifyContent: FlexAlign.Start }) {
        this.actionButton('Backend', () => {
          this.report(`backend: ${KylinKeystore.backendName()}`);
        })
        this.actionButton('Set', () => {
          const current = this.value;
          KylinKeystore.set(this.name, current);
          this.value = '';
          this.report(`stored ${this.name} (${current.length} chars)`);
        })
        this.actionButton('Get', () => {
          const secret: Secret | null = KylinKeystore.get(this.name);
          if (secret === null) {
            this.report(`get ${this.name}: no entry`);
          } else {
            this.report(`get ${this.name}: ${secret.toString()} (${secret.expose().length} chars)`);
          }
        })
        this.actionButton('Delete', () => {
          KylinKeystore.delete(this.name);
          this.report(`deleted ${this.name}`);
        })
        this.actionButton('Exists', () => {
          this.report(`exists ${this.name}: ${KylinKeystore.exists(this.name)}`);
        })
      }
      .width('100%')
      .gap({ main: 8, cross: 8 })

      Button('Run self-test (E2E-23)')
        .width('100%')
        .onClick(() => {
          this.output = runSelfTest();
        })

      Scroll() {
        Text(this.output)
          .fontSize(12)
          .fontFamily('monospace')
          .width('100%')
          .textAlign(TextAlign.Start)
      }
      .layoutWeight(1)
      .width('100%')
    }
    .padding(24)
    .width('100%')
    .height('100%')
  }
}
